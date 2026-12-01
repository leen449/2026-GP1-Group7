"""
CrashLens · report generation route.

Creates one official report for a reviewed accident case, stores the report
record, builds the PDF with the real verification QR, saves its SHA-256 hash,
uploads the exact PDF to Firebase Storage, and links it to the accident case.

If the case already has a report, the same stored PDF information is returned
without allocating a new report number.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from firebase_admin import firestore

from models.report import DamageItem, ReportInput, UserInfo, VehicleInfo
from routes.verify import BASE_URL
from services import report_verification_service as verification_service
from services.report_pdf_service import build_report_pdf
from services.report_storage_service import upload_report_pdf
from services.report_store import get_store


router = APIRouter()

_ALLOWED_STATUS = "تمت المراجعة"  # only generate a report for a reviewed case
# A case referred to the human specialist (شيخ المعارض) can also get a report
# — a preliminary one, clearly marked as not admin-reviewed and carrying no
# repair-cost figures (see is_referral_report below) — without waiting for it
# to reach _ALLOWED_STATUS.
_REFERRAL_STATUS = "محالة لشيخ المعارض"


def _required_text(
    data: dict[str, Any],
    field_name: str,
    *,
    source_name: str,
) -> str:
    value = data.get(field_name)

    if value is None or not str(value).strip():
        raise HTTPException(
            status_code=422,
            detail=f"Missing required field '{field_name}' in {source_name}",
        )

    return str(value).strip()


def _severity_label(raw: Any) -> str:
    if raw is None or not str(raw).strip():
        return "غير محدد"
    return str(raw).strip()


def _priced_sum_matches(total: Any, priced_sum: float) -> bool:
    try:
        return round(float(total), 2) == round(priced_sum, 2)
    except (TypeError, ValueError):
        return False


def _assert_current_cost_snapshot(case_reference, case_data: dict[str, Any]) -> None:
    """
    Revisioned cost records must be a coherent finalized snapshot. Legacy
    cases with no costRevision keep the previous report path.
    """
    if case_data.get("costRevision") is None:
        return

    state = str(case_data.get("costState") or "").strip()
    if (
        state != "complete"
        or case_data.get("costEstimateStale")
        or not case_data.get("costEstimateComplete")
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "Cost estimation is not a complete, current snapshot. "
                "Resolve running, stale, failed, or incomplete estimates "
                "before generating the report."
            ),
        )

    revision = case_data.get("costRevision")
    priced_sum = 0.0
    any_items = False
    for image_snapshot in case_reference.collection("images").stream():
        for item_snapshot in image_snapshot.reference.collection("costItems").stream():
            item = item_snapshot.to_dict() or {}
            # Soft-deleted items stay in Firestore for audit (see
            # delete_admin_damage) but never count toward estimatedCostSar
            # (see _recalculate_admin_totals) — this check must agree with
            # that exclusion, or a case with any admin-removed damage would
            # always fail here with a false "sum mismatch"/"unpriced lines"/
            # "revision mismatch" error over data that was never supposed to
            # count in the first place.
            if item.get("removedByAdmin"):
                continue
            any_items = True
            if item.get("costRevision") != revision:
                raise HTTPException(
                    status_code=422,
                    detail="Cost line items do not match the case costRevision.",
                )
            line_cost = item.get("lineCostSar")
            if line_cost is None:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "Current-revision cost items include unpriced lines. "
                        "Resolve them before generating the report."
                    ),
                )
            priced_sum += float(line_cost)

    if not any_items:
        raise HTTPException(
            status_code=422,
            detail="No cost line items were found for the current costRevision.",
        )

    if not _priced_sum_matches(case_data.get("estimatedCostSar"), priced_sum):
        raise HTTPException(
            status_code=422,
            detail="Priced costItems do not sum to estimatedCostSar.",
        )


def _part_from_panel_id(panel_id: str) -> str:
    """cost_v2 panel_id is "{case_id}:{part_label}" or, for the per-image identity
    fallback (no overlapping part found), "{case_id}:{table_key}:{image_id}" -- see
    services/cost_v2/run_offline.py's PANEL IDENTITY docs. Either way the part/
    hours-key name is the SECOND colon-separated segment."""
    parts = str(panel_id or "").split(":")
    return parts[1] if len(parts) >= 2 else str(panel_id or "")


def _read_damage_items_from_lines(
    lines: list, *, missing_detail: str,
) -> list[DamageItem]:
    """
    Shared by the cost-v2 (OLD, legacy cases only) and cost-FINAL (live) display
    paths: both store a case-level list of already-priced lines in exactly this
    shape -- build the report's damage rows straight from it, no Firestore
    subcollection read needed, unlike the v1 path below.
    """
    damages: list[DamageItem] = []

    for line in lines:
        if not isinstance(line, dict):
            continue
        damage_type = line.get("damage")
        if damage_type is None or not str(damage_type).strip():
            continue
        line_sar = line.get("line_sar")
        if line_sar is None:
            continue  # not priced -- same "leave it off the report" rule as v1
        # "damages" (plural, all distinct damage types merged onto this one
        # priced panel line by D3) is only present on lines computed after this
        # field was added -- older cases keep showing just the single winning
        # damage. See _compute_cost_v2_shadow's panel_damages comment.
        all_damages = line.get("damages")
        type_label = (
            " + ".join(str(d).strip() for d in all_damages if str(d).strip())
            if isinstance(all_damages, list) and all_damages
            else str(damage_type).strip()
        )
        damages.append(
            DamageItem(
                type=type_label,
                part=_part_from_panel_id(line.get("panel_id")) or None,
                severity=_severity_label(line.get("severity")),
                cost_sar=float(line_sar),
            )
        )

    if not damages:
        raise HTTPException(status_code=422, detail=missing_detail)

    return damages


def _read_damage_items_from_v2(case_data: dict[str, Any]) -> list[DamageItem]:
    """OLD / SUPERSEDED FOR DISPLAY -- only reached for a case that predates the
    final cost rule and still has displayCostSource=='v2' stored from before. See
    _read_damage_items_from_final() for the live path."""
    return _read_damage_items_from_lines(
        case_data.get("costV2Lines") or [],
        missing_detail=(
            "Cost rule v2 produced no priced line items for this case. "
            "Resolve this administratively before generating the report."
        ),
    )


def _read_damage_items_from_final(case_data: dict[str, Any]) -> list[DamageItem]:
    """Cost rule FINAL display path (report Section 4.3.3, see
    services/cost_final_rule.py): build the report's damage rows from the case's
    own costFinalLines."""
    return _read_damage_items_from_lines(
        case_data.get("costFinalLines") or [],
        missing_detail=(
            "The final cost rule produced no priced line items for this case. "
            "Resolve this administratively before generating the report."
        ),
    )


def _vehicle_year(vehicle_data: dict[str, Any]) -> int:
    raw_year = vehicle_data.get("year")

    if raw_year is None or not str(raw_year).strip():
        raise HTTPException(
            status_code=422,
            detail="Missing required field 'year' in vehicle document",
        )

    try:
        return int(str(raw_year).strip())
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid vehicle year: {raw_year}",
        ) from exc


def _read_damage_items(
    case_reference,
    case_data: dict[str, Any],
    *,
    require_pricing: bool = True,
) -> list[DamageItem]:
    """
    Read PRICED damage line-items from either:

    1) case document field:
       accidentCase/{caseId}.damageAnalysis[*].detections[*]
       (legacy case shape — no cost data exists for it, so cost_sar stays 0.0
       here; unrelated to cost estimation, which only the current shape below has)

    or, for the current case structure:

    2) images subcollection:
       accidentCase/{caseId}/images/{imageId}/costItems/{itemId}
       (written by cost_estimation_services.py — the same priced damageType/
       lineCostSar line items the Case Details screen already shows)

    A costItem whose lineCostSar is still null (unassigned / no matching
    labor-hours row — see the case's reviewReasons) is left OFF the official
    report rather than shown as a misleading "0.00 SAR" on a signed document;
    that case should be resolved administratively before its report is issued.

    `require_pricing=False` is for a referral-case report only: a case
    referred to the specialist may legitimately have no priced (or no) cost
    items at all — that can be exactly why it was referred. In that mode the
    cost-snapshot coherence check is skipped (it's purely about pricing, not
    applicable to a case with no reliable pricing), unpriced items are still
    included with a 0.0 placeholder cost (never rendered — see
    report_pdf_service.py / report_verification_service.py, which suppress
    cost figures for a referral report), and finding zero items is not an
    error. This never changes behavior for the default/normal path.
    """
    damages: list[DamageItem] = []
    legacy_damages: list[DamageItem] = []

    if require_pricing:
        _assert_current_cost_snapshot(case_reference, case_data)

    # ── First: read the structure currently used by existing cases ──────────
    damage_analysis = case_data.get("damageAnalysis")

    if isinstance(damage_analysis, list):
        for analysis_item in damage_analysis:
            if not isinstance(analysis_item, dict):
                continue

            detections = analysis_item.get("detections")

            if not isinstance(detections, list):
                continue

            severity = _severity_label(analysis_item.get("severity"))

            for detection in detections:
                if not isinstance(detection, dict):
                    continue

                damage_type = detection.get("label")

                if damage_type is None or not str(damage_type).strip():
                    continue

                legacy_damages.append(
                    DamageItem(
                        type=str(damage_type).strip(),
                        part=(
                            str(detection.get("part")).strip()
                            if detection.get("part") is not None
                            and str(detection.get("part")).strip()
                            else None
                        ),
                        severity=severity,
                        cost_sar=0.0,
                    )
                )

    # ── Second: current structure — PRICED costItems per image ──────────────
    any_cost_items_seen = False

    if not damages:
        for image_snapshot in case_reference.collection("images").stream():
            image_data = image_snapshot.to_dict() or {}

            if image_data.get("hasDamage") is False:
                continue


            cost_item_snapshots = (
                image_snapshot.reference
                .collection("costItems")
                .stream()
            )

            for cost_item_snapshot in cost_item_snapshots:
                cost_item_data = cost_item_snapshot.to_dict() or {}

                if cost_item_data.get("removedByAdmin"):
                    # Soft-deleted items stay in Firestore for audit (see
                    # delete_admin_damage) but never count toward the report,
                    # matching the same exclusion already applied by
                    # _assert_current_cost_snapshot and _recalculate_admin_totals.
                    continue

                any_cost_items_seen = True

                severity = _severity_label(
                    cost_item_data.get("severity")
                    or image_data.get("severity")
                )

                damage_type = cost_item_data.get("damageType")

                if damage_type is None or not str(damage_type).strip():
                    continue

                line_cost = cost_item_data.get("lineCostSar")

                if line_cost is None:
                    if not require_pricing:
                        # Referral report: the type/part/severity are still
                        # real and worth showing; the cost figure is never
                        # rendered for this report kind, so 0.0 is a safe
                        # placeholder rather than a fabricated real cost.
                        damages.append(
                            DamageItem(
                                type=str(damage_type).strip(),
                                part=(
                                    str(cost_item_data.get("part")).strip()
                                    if cost_item_data.get("part") is not None
                                    and str(cost_item_data.get("part")).strip()
                                    else None
                                ),
                                severity=severity,
                                cost_sar=0.0,
                            )
                        )
                    continue   # not priced yet — leave off the official report

                damages.append(
                    DamageItem(
                        type=str(damage_type).strip(),
                        part=(
                            str(cost_item_data.get("part")).strip()
                            if cost_item_data.get("part") is not None
                            and str(cost_item_data.get("part")).strip()
                            else None
                        ),
                        severity=severity,
                        cost_sar=float(line_cost),
                    )
                )

    # Prefer the priced current records. Keep the legacy shape only as a
    # compatibility fallback when no costItems exist at all.
    if not damages and legacy_damages and not any_cost_items_seen:
        damages = legacy_damages

    if not damages and not require_pricing:
        # A referred case may legitimately have no detected/priced damage at
        # all — that's not an error for a preliminary, unreviewed report.
        return damages

    if not damages:
        if any_cost_items_seen:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Cost estimation has run for this case but produced no priced "
                    "line items (all damages are unassigned or missing labor-hours "
                    "data). Resolve this administratively before generating the report."
                ),
            )
        raise HTTPException(
            status_code=422,
            detail=(
                "No priced damage line items were found for this case. "
                "Run cost estimation (POST /cost/{case_id}) before generating the report."
            ),
        )

    return damages

def _build_report_input(
    *,
    case_reference,
    case_data: dict[str, Any],
    user_data: dict[str, Any],
    vehicle_data: dict[str, Any],
    is_referral_report: bool = False,
) -> ReportInput:
    najm_report = case_data.get("najimReport") or {}

    if not isinstance(najm_report, dict):
        raise HTTPException(
            status_code=422,
            detail="'najimReport' must be an object in the case document",
        )

    accident_number = _required_text(
        najm_report,
        "accidentNumber",
        source_name="case.najimReport",
    )

    user = UserInfo(
        name=_required_text(
            user_data,
            "name",
            source_name="user document",
        ),
        national_id=_required_text(
            user_data,
            "nationalID",
            source_name="user document",
        ),
        phone=_required_text(
            user_data,
            "phoneNumber",
            source_name="user document",
        ),
    )

    vehicle = VehicleInfo(
        make=_required_text(
            vehicle_data,
            "make",
            source_name="vehicle document",
        ),
        model=_required_text(
            vehicle_data,
            "model",
            source_name="vehicle document",
        ),
        color=_required_text(
            vehicle_data,
            "color",
            source_name="vehicle document",
        ),
        year=_vehicle_year(vehicle_data),
        vin=_required_text(
            vehicle_data,
            "chassisNumber",
            source_name="vehicle document",
        ),
    )

    # Display switch (see cost_estimation_services.py's _resolve_display_final): a
    # referral report never carries real cost figures regardless of displayCostSource,
    # so it always takes the existing v1-shaped path (require_pricing=False already
    # suppresses the rendered cost there) -- only a normal report can show a
    # final-rule/v2 breakdown.
    display_source = str(case_data.get("displayCostSource") or "").strip()
    use_final = not is_referral_report and display_source == "final"
    # OLD / SUPERSEDED FOR DISPLAY -- only reached for a case that predates the final
    # cost rule and still has "v2" stored in displayCostSource from before. New cases
    # always get use_final above; this branch exists purely so those old cases keep
    # rendering the same v2-shaped report they always did, instead of silently falling
    # through to the v1 path below with a now-stale displayCostSar.
    use_v2 = not is_referral_report and display_source == "v2"

    if use_final:
        # The v1 cost-snapshot integrity gate still applies: the final rule is
        # computed FROM these same costItems (see _compute_cost_final), so an
        # incomplete/incoherent v1 snapshot is just as disqualifying here.
        if not is_referral_report:
            _assert_current_cost_snapshot(case_reference, case_data)
        damages = _read_damage_items_from_final(case_data)
        display_total = case_data.get("displayCostSar")
        total_override = float(display_total) if isinstance(display_total, (int, float)) else None
        cost_config = case_data.get("costFinalConfig") or {}
        cost_kwargs = dict(
            total_cost_sar_override=total_override,
            cost_source="final",
            cost_rule_version=cost_config.get("rule_version"),
            cost_table=cost_config.get("table"),
            cost_rate_sar=cost_config.get("rate"),
        )
    elif use_v2:
        if not is_referral_report:
            _assert_current_cost_snapshot(case_reference, case_data)
        damages = _read_damage_items_from_v2(case_data)
        display_total = case_data.get("displayCostSar")
        total_override = float(display_total) if isinstance(display_total, (int, float)) else None
        cost_config = case_data.get("costV2Config") or {}
        cost_kwargs = dict(
            total_cost_sar_override=total_override,
            cost_source="v2",
            cost_rule_version=cost_config.get("rule_version"),
            cost_table=cost_config.get("table"),
            cost_rate_sar=cost_config.get("rate"),
        )
    else:
        damages = _read_damage_items(
            case_reference,
            case_data,
            require_pricing=not is_referral_report,
        )
        cost_kwargs = {}

    # Single case-level severity (MAX over images, written by
    # damage_detection.py as accidentCase.overallSeverity) — shown once on
    # the report instead of repeating severity on every damage row.
    overall_severity = _severity_label(case_data.get("overallSeverity"))

    referral_reasons = None
    if is_referral_report:
        referral_reasons = [
            str(r) for r in (case_data.get("referralReasonsAr") or [])
        ]

    return ReportInput(
        accident_number=accident_number,
        user=user,
        vehicle=vehicle,
        damages=damages,
        overall_severity=overall_severity,
        is_referral_report=is_referral_report,
        referral_reasons=referral_reasons,
        **cost_kwargs,
    )


@router.post("/cases/{case_id}/generate")
def generate_case_report(
    case_id: str,
    objection_finalization: bool = False,
):
    """
    Generate an official report once for a reviewed accident case.

    First request:
      * creates and stores the signed report record,
      * creates the real verification QR,
      * builds the final PDF,
      * saves the PDF fingerprint,
      * uploads the exact PDF to Firebase Storage,
      * links the report to the accident case.

    Later requests:
      * return the same reportId and reportPdfUrl,
      * do not allocate a new report number.
    """
    case_id = case_id.strip()

    if not case_id:
        raise HTTPException(
            status_code=400,
            detail="case_id is required",
        )

    db = firestore.client()

    case_reference = (
        db.collection("accidentCase")
        .document(case_id)
    )

    case_snapshot = case_reference.get()

    if not case_snapshot.exists:
        raise HTTPException(
            status_code=404,
            detail=f"Case not found: {case_id}",
        )

    case_data = case_snapshot.to_dict() or {}

    # The report was already issued for this case:
    # return the same stored PDF instead of creating another report number.
    existing_report_id = case_data.get("reportId")
    existing_pdf_url = case_data.get("reportPdfUrl")
    existing_pdf_path = case_data.get("reportPdfPath")

    if (
    existing_report_id
    and existing_pdf_url
    and not objection_finalization
    ):
        return {
            "created": False,
            "message": "Report already exists",
            "caseId": case_id,
            "reportId": existing_report_id,
            "reportNumber": case_data.get("reportNumber"),
            "verifyUrl": case_data.get("reportVerifyUrl"),
            "pdfUrl": existing_pdf_url,
            "pdfPath": existing_pdf_path,
        }

    current_status = str(case_data.get("status") or "").strip()

    if objection_finalization:
        objections = (
            db.collection("objection")
            .where("caseId", "==", case_id)
            .where("objectionStatus", "==", "قيد تعديل الحالة")
            .limit(1)
            .stream()
        )

        objection_snapshot = next(objections, None)

        if objection_snapshot is None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "A new report can only be generated while an accepted "
                    "objection is in the case-editing stage."
            ),
        )

        if not existing_report_id:
            raise HTTPException(
                status_code=409,
                detail="No previous report exists for this objection.",
        )

    if not objection_finalization and current_status not in (
        _ALLOWED_STATUS,
        _REFERRAL_STATUS,
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "The report can only be generated when the case status is "
                f"'{_ALLOWED_STATUS}' or '{_REFERRAL_STATUS}'. "
                f"Current status: '{current_status or 'غير محدد'}'"
        ),
    )

    # A referral report is preliminary and never carries a real cost
    # estimate — objection_finalization always regenerates a normal,
    # already-reviewed report, so it can never also be a referral report.
    is_referral_report = (
        not objection_finalization and current_status == _REFERRAL_STATUS
    )

    owner_id = _required_text(
        case_data,
        "ownerId",
        source_name="case document",
    )

    vehicle_id = _required_text(
        case_data,
        "vehicleId",
        source_name="case document",
    )

    user_snapshot = (
        db.collection("users")
        .document(owner_id)
        .get()
    )

    if not user_snapshot.exists:
        raise HTTPException(
            status_code=404,
            detail=f"User document not found: {owner_id}",
        )

    vehicle_snapshot = (
        db.collection("vehicles")
        .document(vehicle_id)
        .get()
    )

    if not vehicle_snapshot.exists:
        raise HTTPException(
            status_code=404,
            detail=f"Vehicle document not found: {vehicle_id}",
        )

    user_data = user_snapshot.to_dict() or {}
    vehicle_data = vehicle_snapshot.to_dict() or {}

    # Validate all required case data before allocating an official report number.
    report_input = _build_report_input(
        case_reference=case_reference,
        case_data=case_data,
        user_data=user_data,
        vehicle_data=vehicle_data,
        is_referral_report=is_referral_report,
    )

    store = get_store()

    try:
        # Handoff Step B:
        # create, sign and store the report record, then create its real QR.
        record, verify_url, qr_png = verification_service.create_report(
            report_input,
            BASE_URL,
            store,
        )

        # Build the final PDF using that exact QR image.
        pdf_bytes = build_report_pdf(
            record=record,
            qr_png=qr_png,
            is_referral_report=is_referral_report,
        )

        # Handoff Step C:
        # attach the SHA-256 fingerprint of this exact finalized PDF.
        record = verification_service.attach_pdf_hash(
            report_id=record.report_id,
            pdf_bytes=pdf_bytes,
            store=store,
        )

        # Keep the exact PDF so later requests open the same file.
        pdf_path, pdf_url = upload_report_pdf(
            case_id=case_id,
            report_id=record.report_id,
            pdf_bytes=pdf_bytes,
        )
        if objection_finalization:
            old_report = store.get(existing_report_id)

            if old_report is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Previous report not found: {existing_report_id}",
        )

            # First point the case to the newly generated report.
            case_reference.update({
                "reportId": record.report_id,
                "reportNumber": record.report_number,
                "reportPdfPath": pdf_path,
                "reportPdfUrl": pdf_url,
                "reportVerifyUrl": verify_url,
                "reportCreatedAt": firestore.SERVER_TIMESTAMP,
                "status": _ALLOWED_STATUS,
    })

            # The previous report remains stored, but is no longer the current report.
            old_report.status = "superseded"
            store.save(old_report)

         # The objection is now fully finalized.
            objection_snapshot.reference.update({
                "objectionStatus": "تم قبول الاعتراض",
                "resolvedAt": firestore.SERVER_TIMESTAMP,
    })

        else:
        # Normal first-time report generation.
            case_reference.update({
                "reportId": record.report_id,
                "reportNumber": record.report_number,
                "reportPdfPath": pdf_path,
                "reportPdfUrl": pdf_url,
                "reportVerifyUrl": verify_url,
                "reportCreatedAt": firestore.SERVER_TIMESTAMP,
    })

        return {
            "created": True,
            "message": "Report generated successfully",
            "caseId": case_id,
            "reportId": record.report_id,
            "reportNumber": record.report_number,
            "verifyUrl": verify_url,
            "pdfUrl": pdf_url,
            "pdfPath": pdf_path,
        }

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate report: {exc}",
        ) from exc

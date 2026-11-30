import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

class AddVehicleScreen extends StatefulWidget {
  const AddVehicleScreen({super.key});

  @override
  State<AddVehicleScreen> createState() => _AddVehicleScreenState();
}

class _AddVehicleScreenState extends State<AddVehicleScreen> {
  final _formKey = GlobalKey<FormState>();

  final TextEditingController _arabicPlateController = TextEditingController();
  final TextEditingController _modelController = TextEditingController();
  final TextEditingController _colorController = TextEditingController();
  final TextEditingController _makeController = TextEditingController();
  final TextEditingController _yearController = TextEditingController();
  final TextEditingController _chassisController = TextEditingController();

  bool _isLoading = false;

  // نوع الطلاء: يُعرض للمستخدم بالعربية، ويُخزَّن بمفتاح ثابت يقرأه الـ backend
  // (get_paint_factor يقبل المفتاح أو النص العربي).
  String? _paintCategory;
  static const List<Map<String, String>> _paintCategories = [
    {'key': 'solid', 'label': 'سادة'},
    {'key': 'metallic', 'label': 'ميتاليك'},
    {'key': 'pearl', 'label': 'لؤلؤي'},
    {'key': 'tricoat', 'label': 'مطفي'},
  ];

  @override
  void dispose() {
    _arabicPlateController.dispose();
    _modelController.dispose();
    _colorController.dispose();
    _makeController.dispose();
    _yearController.dispose();
    _chassisController.dispose();
    super.dispose();
  }

  Future<void> _addVehicle() async {
    if (!_formKey.currentState!.validate()) return;

    final user = FirebaseAuth.instance.currentUser;
    if (user == null) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('User not logged in')));
      return;
    }

    setState(() => _isLoading = true);

    try {
      final phone = user.phoneNumber;
      String ownerId = user.uid;

      if (phone != null) {
        final query = await FirebaseFirestore.instance
            .collection('users')
            .where('phoneNumber', isEqualTo: phone)
            .limit(1)
            .get();

        if (query.docs.isNotEmpty) {
          ownerId = query.docs.first.id;
        }
      }

      final normalizedArabicPlate = _normalizeArabicPlateNumber(
        _arabicPlateController.text,
      );

      await FirebaseFirestore.instance.collection('vehicles').add({
        'plateNumber': normalizedArabicPlate,
        'arabicPlateNumber': normalizedArabicPlate,
        'model': _modelController.text.trim(),
        'color': _colorController.text.trim(),
        'paintCategory': _paintCategory,
        'make': _makeController.text.trim(),
        'year': _yearController.text.trim(),
        'chassisNumber': _chassisController.text.trim(),
        'ownerId': ownerId,
        'createdAt': FieldValue.serverTimestamp(),
        'updatedAt': FieldValue.serverTimestamp(),
        'isArchived': false,
      });

      if (!mounted) return;

      await showDialog(
        context: context,
        builder: (_) =>
            const _SuccessDialog(message: 'تمت إضافة المركبة بنجاح'),
      );

      if (!mounted) return;
      Navigator.pop(context);
    } catch (e) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('Failed to add vehicle: $e')));
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  InputDecoration _fieldDecoration() {
    return InputDecoration(
      filled: true,
      fillColor: Colors.white,
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Color(0xFFDDE7F3)),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Color(0xFF2563EB), width: 1.4),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Colors.red),
      ),
      focusedErrorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: Colors.red, width: 1.4),
      ),
    );
  }

  Widget _buildField({
    required String label,
    required TextEditingController controller,
    TextInputType? keyboardType,
    String? Function(String?)? validator,
    String? hintText,
    TextDirection textDirection = TextDirection.rtl,
    List<TextInputFormatter>? inputFormatters,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        SizedBox(
          width: double.infinity,
          child: Text(
            label,
            textAlign: TextAlign.right,
            textDirection: TextDirection.rtl,
            style: const TextStyle(
              fontSize: 13,
              color: Color(0xFF071A3D),
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
        const SizedBox(height: 6),
        TextFormField(
          controller: controller,
          keyboardType: keyboardType,
          validator: validator,
          inputFormatters: inputFormatters,
          textAlign: TextAlign.right,
          textAlignVertical: TextAlignVertical.center,
          textDirection: textDirection,
          decoration: _fieldDecoration().copyWith(
            errorMaxLines: 3,
            hintText: hintText,
            hintTextDirection: TextDirection.rtl,
          ),
        ),
      ],
    );
  }

  Widget _buildDropdownField({
    required String label,
    required String? value,
    required List<Map<String, String>> items,
    required void Function(String?) onChanged,
    String? Function(String?)? validator,
    String? hintText,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        SizedBox(
          width: double.infinity,
          child: Text(
            label,
            textAlign: TextAlign.right,
            textDirection: TextDirection.rtl,
            style: const TextStyle(
              fontSize: 13,
              color: Color(0xFF071A3D),
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
        const SizedBox(height: 6),
        DropdownButtonFormField<String>(
          value: value,
          isExpanded: true,
          dropdownColor: Colors.white,
          borderRadius: BorderRadius.circular(14),
          alignment: AlignmentDirectional.centerEnd,
          icon: const Icon(
            Icons.keyboard_arrow_down_rounded,
            color: Color(0xFF071A3D),
          ),
          validator: validator,
          onChanged: onChanged,
          decoration: _fieldDecoration().copyWith(
            errorMaxLines: 3,
            hintText: hintText,
            hintTextDirection: TextDirection.rtl,
          ),
          items: items
              .map(
                (item) => DropdownMenuItem<String>(
                  value: item['key'],
                  child: Text(
                    item['label']!,
                    textAlign: TextAlign.right,
                    textDirection: TextDirection.rtl,
                    style: const TextStyle(
                      fontSize: 14,
                      color: Color(0xFF071A3D),
                    ),
                  ),
                ),
              )
              .toList(),
        ),
      ],
    );
  }

  String _toEnglishDigits(String input) {
    const arabicIndic = ['٠', '١', '٢', '٣', '٤', '٥', '٦', '٧', '٨', '٩'];
    const easternArabicIndic = ['۰', '۱', '۲', '۳', '۴', '۵', '۶', '۷', '۸', '۹'];
    const english = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9'];

    for (int i = 0; i < english.length; i++) {
      input = input
          .replaceAll(arabicIndic[i], english[i])
          .replaceAll(easternArabicIndic[i], english[i]);
    }
    return input;
  }

  String _toArabicDigits(String input) {
    const english = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9'];
    const arabic = ['٠', '١', '٢', '٣', '٤', '٥', '٦', '٧', '٨', '٩'];

    for (int i = 0; i < english.length; i++) {
      input = input.replaceAll(english[i], arabic[i]);
    }
    return input;
  }

  String _normalizeArabicPlateNumber(String input) {
    final value = _toArabicDigits(input.trim().replaceAll(' ', ''));

    final numbersOnly = value.replaceAll(RegExp(r'[^0-9٠-٩۰-۹]'), '');
    final lettersOnly = value.replaceAll(RegExp(r'[^ء-ي]'), '');

    if (numbersOnly.isEmpty || lettersOnly.isEmpty) {
      return value;
    }

    final spacedLetters = lettersOnly.split('').join(' ');

    return '$numbersOnly $spacedLetters'.trim();
  }

  String? _validateArabicPlateNumber(String? value) {
    if (value == null || value.trim().isEmpty) {
      return 'هذا الحقل مطلوب';
    }

    final input = value.trim().replaceAll(' ', '');

    if (!RegExp(r'^[ء-ي0-9٠-٩۰-۹]+$').hasMatch(input)) {
      return 'استخدم حروف عربية وأرقام فقط';
    }

    final letters = input.replaceAll(RegExp(r'[^ء-ي]'), '');
    final numbers = input.replaceAll(RegExp(r'[^0-9٠-٩]'), '');

    if (numbers.isEmpty ||
        numbers.length > 4 ||
        letters.isEmpty ||
        letters.length > 3) {
      return 'رقم اللوحة يجب أن يحتوي على 1-4 أرقام و 1-3 أحرف';
    } else {
      return null;
    }
  }

  String? _validateYear(String? value) {
    if (value == null || value.trim().isEmpty) {
      return 'هذا الحقل مطلوب';
    }

    final input = value.trim();

    if (!RegExp(r'^\d+$').hasMatch(input)) {
      return 'السنة يجب أن تحتوي على أرقام فقط';
    }

    final year = int.tryParse(input);
    final currentYear = DateTime.now().year;
    final maxYear = currentYear + 1;

    if (year == null) {
      return 'السنة غير صحيحة';
    }

    if (year < 1900 || year > maxYear) {
      return 'السنة يجب أن تكون بين 1900 و $maxYear';
    }

    return null;
  }

  String? _validateChassisNumber(String? value) {
    if (value == null || value.trim().isEmpty) {
      return 'هذا الحقل مطلوب';
    }

    final input = value.trim().toUpperCase();

    if (input.length != 17) {
      return 'رقم الهيكل يجب أن يكون 17 خانة بالضبط';
    }

    if (!RegExp(r'^[A-Z0-9]{17}$').hasMatch(input)) {
      return 'استخدم حروف إنجليزية وأرقام فقط';
    }

    return null;
  }

  String? _validateRequired(String? value) {
    if (value == null || value.trim().isEmpty) {
      return 'هذا الحقل مطلوب';
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        backgroundColor: const Color(0xFFF7FAFF),
        appBar: AppBar(
          automaticallyImplyLeading: false,

          // 👇 هذا هو الحل
          leading: Transform(
            alignment: Alignment.center,
            transform: Matrix4.rotationY(3.1416), // يعكس السهم
            child: IconButton(
              icon: const Icon(
                Icons.arrow_forward_ios_rounded,
                color: Color(0xFF071A3D),
                size: 22,
              ),
              onPressed: () => Navigator.pop(context),
            ),
          ),

          elevation: 0,
          backgroundColor: const Color(0xFFF7FAFF),
          centerTitle: true,
          surfaceTintColor: const Color(0xFFF7FAFF),

          title: const Text(
            'إضافة مركبة',
            textDirection: TextDirection.rtl,
            style: TextStyle(
              color: Color(0xFF071A3D),
              fontWeight: FontWeight.w900,
              fontSize: 22,
            ),
          ),
        ),
        body: SafeArea(
          child: Form(
            key: _formKey,
            autovalidateMode: AutovalidateMode.onUserInteraction,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 12),
              child: ListView(
                children: [
                  _buildField(
                    label: 'رقم اللوحة',
                    controller: _arabicPlateController,
                    validator: _validateArabicPlateNumber,
                    textDirection: TextDirection.rtl,
                    keyboardType: TextInputType.text,
                    inputFormatters: [
                      FilteringTextInputFormatter.allow(
                        RegExp(r'[ء-ي0-9٠-٩۰-۹\s]'),
                      ),
                      TextInputFormatter.withFunction((oldValue, newValue) {
                        final converted = _toArabicDigits(newValue.text);
                        return TextEditingValue(
                          text: converted,
                          selection: TextSelection.collapsed(
                            offset: converted.length,
                          ),
                        );
                      }),
                    ],
                  ),
                  const SizedBox(height: 14),
                  _buildField(
                    label: 'ماركة المركبة',
                    controller: _makeController,
                    validator: _validateRequired,
                    textDirection: TextDirection.rtl,
                  ),
                  const SizedBox(height: 14),
                  _buildField(
                    label: 'طراز المركبة',
                    controller: _modelController,
                    validator: _validateRequired,
                    textDirection: TextDirection.rtl,
                  ),
                  const SizedBox(height: 14),
                  _buildField(
                    label: 'السنة',
                    controller: _yearController,
                    keyboardType: TextInputType.number,
                    validator: _validateYear,
                    textDirection: TextDirection.ltr,
                    inputFormatters: [
                      TextInputFormatter.withFunction((oldValue, newValue) {
                        final converted = _toEnglishDigits(newValue.text);
                        return TextEditingValue(
                          text: converted,
                          selection: TextSelection.collapsed(
                            offset: converted.length,
                          ),
                        );
                      }),
                    ],
                  ),
                  const SizedBox(height: 14),
                  _buildField(
                    label: 'اللون',
                    controller: _colorController,
                    validator: _validateRequired,
                    textDirection: TextDirection.rtl,
                  ),
                  const SizedBox(height: 14),
                  _buildDropdownField(
                    label: 'نوع الطلاء',
                    value: _paintCategory,
                    items: _paintCategories,
                    hintText: 'اختر نوع الطلاء',
                    validator: (v) =>
                        (v == null || v.isEmpty) ? 'هذا الحقل مطلوب' : null,
                    onChanged: (v) => setState(() => _paintCategory = v),
                  ),
                  const SizedBox(height: 14),
                  _buildField(
                    label: 'رقم الهيكل',
                    controller: _chassisController,
                    validator: _validateChassisNumber,
                    textDirection: TextDirection.ltr,
                  ),
                  const SizedBox(height: 28),
                  SizedBox(
                    height: 50,
                    child: ElevatedButton(
                      onPressed: _isLoading ? null : _addVehicle,

                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF1E3A6E),
                        foregroundColor: Colors.white,

                        disabledBackgroundColor: const Color(
                          0xFF1E3A6E,
                        ).withOpacity(0.7),

                        padding: const EdgeInsets.symmetric(
                          horizontal: 24,
                          vertical: 14,
                        ),

                        minimumSize: const Size(0, 48),

                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(30),
                        ),

                        elevation: 0,
                      ),

                      child: _isLoading
                          ? const SizedBox(
                              width: 22,
                              height: 22,
                              child: CircularProgressIndicator(
                                strokeWidth: 2.5,
                                color: Colors.white,
                              ),
                            )
                          : const FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Text(
                                '+ إضافة مركبة',
                                textDirection: TextDirection.rtl,
                                style: TextStyle(
                                  fontWeight: FontWeight.w700,
                                  fontSize: 15,
                                ),
                              ),
                            ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _SuccessDialog extends StatelessWidget {
  final String message;

  const _SuccessDialog({required this.message});

  @override
  Widget build(BuildContext context) {
    const Color primaryBlue = Color(0xFF1E3A6E);

    return Dialog(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: const BorderSide(color: Color(0xFFDDE7F3)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 18),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const CircleAvatar(
              radius: 26,
              backgroundColor: Colors.green,
              child: Icon(Icons.check, color: Colors.white, size: 34),
            ),
            const SizedBox(height: 18),
            Text(
              message,
              textAlign: TextAlign.center,
              textDirection: TextDirection.rtl,
              style: const TextStyle(
                fontSize: 14,
                color: Color(0xFF071A3D),
                height: 1.4,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 20),
            SizedBox(
              width: 114,
              height: 40,
              child: ElevatedButton(
                onPressed: () => Navigator.pop(context),
                style: ElevatedButton.styleFrom(
                  backgroundColor: primaryBlue,
                  foregroundColor: Colors.white,
                  elevation: 0,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(22),
                  ),
                ),
                child: const Text(
                  'حسنًا',
                  style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

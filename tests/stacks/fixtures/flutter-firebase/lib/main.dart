import 'package:flutter/material.dart';
import 'screens/login_screen.dart';

void main() => runApp(const CrmApp());

class CrmApp extends StatelessWidget {
  const CrmApp({super.key});
  @override
  Widget build(BuildContext context) => const MaterialApp(home: LoginScreen());
}

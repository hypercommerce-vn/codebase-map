import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'customers_screen.dart';

class LoginScreen extends StatelessWidget {
  const LoginScreen({super.key});

  Future<void> signIn(BuildContext context) async {
    await FirebaseAuth.instance.signInWithEmailAndPassword(email: 'a@b.com', password: 'x');
    Navigator.push(context, MaterialPageRoute(builder: (_) => const CustomersScreen()));
  }

  @override
  Widget build(BuildContext context) => ElevatedButton(onPressed: () => signIn(context), child: const Text('Login'));
}

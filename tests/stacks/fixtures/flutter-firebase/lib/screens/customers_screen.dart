import 'package:flutter/material.dart';
import '../services/customer_service.dart';

class CustomersScreen extends StatelessWidget {
  const CustomersScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final service = CustomerService();
    return StreamBuilder(
      stream: service.listCustomers(),
      builder: (context, snap) => FloatingActionButton(onPressed: () => service.createCustomer('a')),
    );
  }
}

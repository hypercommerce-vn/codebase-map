import 'package:cloud_firestore/cloud_firestore.dart';

class CustomerService {
  Stream<QuerySnapshot> listCustomers() {
    return FirebaseFirestore.instance.collection('customers').snapshots();
  }

  Future<void> createCustomer(String name) async {
    await FirebaseFirestore.instance.collection('customers').add({'name': name});
  }
}

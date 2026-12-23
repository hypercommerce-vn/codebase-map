import SwiftUI

struct CustomersView: View {
    @State private var customers: [Customer] = []
    let service = CustomerService()

    var body: some View {
        List(customers) { Text($0.name) }
            .task { await load() }
    }

    func load() async {
        customers = (try? await service.listCustomers()) ?? []
    }
}

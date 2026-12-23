import Foundation

struct CustomerService {
    func listCustomers() async throws -> [Customer] {
        let url = URL(string: "https://api.example.com/api/customers")!
        let (data, _) = try await URLSession.shared.data(from: url)
        return try JSONDecoder().decode([Customer].self, from: data)
    }
}

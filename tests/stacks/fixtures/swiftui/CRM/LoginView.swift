import SwiftUI

struct LoginView: View {
    @State private var loggedIn = false
    var body: some View {
        if loggedIn { CustomersView() } else { Button("Login") { signIn() } }
    }
    func signIn() { loggedIn = true }
}

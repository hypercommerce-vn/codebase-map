mod db;

#[tauri::command]
fn get_customers() -> Result<Vec<db::Customer>, String> {
    db::list_customers().map_err(|e| e.to_string())
}

#[tauri::command]
fn add_customer(name: String, email: String) -> Result<(), String> {
    db::insert_customer(&name, &email).map_err(|e| e.to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![get_customers, add_customer])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

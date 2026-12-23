use rusqlite::{params, Connection, Result};

#[derive(serde::Serialize)]
pub struct Customer {
    pub name: String,
    pub email: String,
}

fn open_db() -> Result<Connection> {
    Connection::open("crm.db")
}

pub fn list_customers() -> Result<Vec<Customer>> {
    let conn = open_db()?;
    let mut stmt = conn.prepare("SELECT name, email FROM customers")?;
    let rows = stmt.query_map([], |row| {
        Ok(Customer { name: row.get(0)?, email: row.get(1)? })
    })?;
    rows.collect()
}

pub fn insert_customer(name: &str, email: &str) -> Result<()> {
    let conn = open_db()?;
    conn.execute("INSERT INTO customers (name, email) VALUES (?1, ?2)", params![name, email])?;
    Ok(())
}

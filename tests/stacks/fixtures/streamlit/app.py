import streamlit as st
from helpers import add_customer, check_login, list_customers

st.title("Customers")

if "user" not in st.session_state:
    email = st.text_input("Email")
    password = st.text_input("Password", type="password")
    if st.button("Login") and check_login(email, password):
        st.session_state.user = email
    st.stop()

st.dataframe(list_customers())

with st.form("new"):
    name = st.text_input("Name")
    mail = st.text_input("Customer email")
    if st.form_submit_button("Add"):
        add_customer(name, mail)
        st.rerun()

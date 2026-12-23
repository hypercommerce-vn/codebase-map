<?php
namespace App\Http\Controllers;

use App\Models\Customer;
use Illuminate\Http\Request;

class CustomerController extends Controller
{
    public function index()
    {
        return view('customers.index', ['customers' => Customer::all()]);
    }

    public function store(Request $request)
    {
        Customer::create($request->validate(['name' => 'required']));
        return redirect('/customers');
    }
}

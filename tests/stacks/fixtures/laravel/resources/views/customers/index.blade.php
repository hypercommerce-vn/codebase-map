<ul>@foreach($customers as $c)<li>{{ $c->name }}</li>@endforeach</ul>
<form method="POST" action="/customers">@csrf<input name="name"></form>

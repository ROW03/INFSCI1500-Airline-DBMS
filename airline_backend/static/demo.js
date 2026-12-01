'use strict';
const el = (id) => document.getElementById(id);
const fields = (form) => Object.fromEntries(new FormData(form));
const money = (dollars) => Number(dollars).toLocaleString('en-US', {style:'currency',currency:'USD'});
let csrf = null;
let user = null;
let pendingBag = null;

function showSession(data) {
  csrf = data.csrf_token;
  user = data.user;
  el('session-status').textContent = user ? 'Signed in: '+user.first_name+' '+user.last_name+' · '+(user.role || 'Customer') : 'Not signed in.';
}

async function api(path, {method='GET', body, quiet=false}={}) {
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (!['GET','HEAD'].includes(method)) headers['X-CSRF-Token'] = csrf || '';
  let response;
  try {
    response = await fetch('/api'+path, {method, headers, credentials:'same-origin',
      body: body === undefined ? undefined : JSON.stringify(body)});
  } catch (error) { throw new Error('Connection failed. Check that the backend is running.'); }
  const data = await response.json();
  if (Object.hasOwn(data,'csrf_token')) showSession(data);
  if (!quiet) {
    el('response').textContent = JSON.stringify(data,null,2);
    el('response-status').textContent = method+' /api'+path+' → '+response.status;
    el('response-status').className = response.ok ? 'success' : 'error';
  }
  if (!response.ok) {
    if (data.error?.code === 'CSRF_REQUIRED') {
      const fresh = await fetch('/api/session',{credentials:'same-origin'});
      showSession(await fresh.json());
      throw new Error('Your session changed. Sign in again, then retry the action.');
    }
    throw new Error(data.error?.message || 'Request failed');
  }
  return data;
}

function handle(id, event, action) {
  el(id).addEventListener(event, async (e) => {
    e.preventDefault();
    const button = e.submitter || (e.target.tagName === 'BUTTON' ? e.target : null);
    if (button) button.disabled = true;
    try { await action(e); }
    catch (error) { el('response-status').textContent += ' · '+error.message; el('response-status').className='error'; }
    finally { if (button) button.disabled = false; }
  });
}

function showBooking(b) {
  el('booking-status').textContent = 'Confirmation '+b.confirmation_code+' · '+b.payment_status+' · '+money(b.total_price);
  el('customer-code').value = b.confirmation_code;
  el('confirmation-code').value = b.confirmation_code;
  el('ticket-id').value = b.tickets[0]?.ticket_id || '';
  el('lookup-surname').value = b.tickets[0]?.passenger_last_name || '';
}

el('demo-account').addEventListener('change', () => {
  const account = el('demo-account').value;
  el('account-type').value = account === 'customer' ? 'customer' : 'employee';
  el('login-email').value = account+'@demo.example';
  el('login-password').value = 'DemoAirline2026!';
});
handle('login-form','submit',async () => {await api('/auth/login',{method:'POST',body:fields(el('login-form'))});pendingBag=null;});
handle('logout-button','click',async () => {
  await api('/auth/logout',{method:'POST',body:{}});pendingBag=null;
  el('booking-status').textContent='Signed out.';
});
handle('register-form','submit',async () => {
  await api('/auth/register',{method:'POST',body:fields(el('register-form'))});
  el('register-form').reset();
});

async function searchFlights() {
  const params = new URLSearchParams(Object.entries(fields(el('search-form'))).filter(([,v])=>v));
  const result = await api('/flights?'+params);
  el('flights').replaceChildren();
  for (const f of result.flights) {
    const row = document.createElement('tr');
    for (const value of [f.flight_number, f.origin_code+' → '+f.destination_code, f.departure_time,
                         f.status, f.departure_gate || 'Unassigned', f.seats_available+'/'+f.total_seats, money(f.base_price)]) {
      const cell=document.createElement('td');cell.textContent=value;row.appendChild(cell);
    }
    const cell=document.createElement('td'), button=document.createElement('button');
    button.type='button';button.textContent='View seats';
    button.addEventListener('click',async () => {
      button.disabled=true;
      try {
        const data=await api('/flights/'+f.flight_id+'/seats');
        el('flight-id').value=f.flight_id;el('operations-flight-id').value=f.flight_id;
        const seats=data.seats.filter(s=>s.available).map(s=>s.seat_number+' ('+s.seat_class+')');
        el('seat-list').textContent=f.flight_number+' available seats: '+(seats.join(', ') || 'Full');
      } catch (error) {el('response-status').textContent=error.message;el('response-status').className='error';}
      finally {button.disabled=false;}
    });
    cell.appendChild(button);row.appendChild(cell);el('flights').appendChild(row);
  }
  if (!result.flights.length) el('seat-list').textContent='No flights match these filters.';
}
handle('search-form','submit',searchFlights);
handle('booking-form','submit',async () => {
  const f=fields(el('booking-form'));
  const result=await api('/bookings',{method:'POST',body:{flight_id:Number(f.flight_id),passengers:[{
    first_name:f.first_name,last_name:f.last_name,date_of_birth:f.date_of_birth,seat_number:f.seat_number}]}});
  showBooking(result.booking);
});
handle('pay-button','click',async()=>showBooking((await api('/bookings/'+encodeURIComponent(el('customer-code').value)+'/payments',
  {method:'POST',body:{method:el('payment-method').value}})).booking));
handle('refresh-booking','click',async()=>showBooking((await api('/bookings/'+encodeURIComponent(el('customer-code').value))).booking));
handle('cancel-button','click',async()=>{
  const result=await api('/bookings/'+encodeURIComponent(el('customer-code').value),{method:'DELETE'});
  el('booking-status').textContent=result.message;
});
handle('lookup-form','submit',async()=>showBooking((await api('/employee/bookings/lookup',
  {method:'POST',body:fields(el('lookup-form'))})).booking));
handle('checkin-button','click',async()=>api('/tickets/'+el('ticket-id').value+'/check-in',{method:'POST',body:{}}));
handle('baggage-form','submit',async()=>{
  const body=fields(el('baggage-form')),ticket=el('ticket-id').value;
  const fingerprint=ticket+':'+body.weight_lb;
  if (!pendingBag || pendingBag.fingerprint!==fingerprint) {
    const proposed=await api('/baggage/tag',{quiet:true});
    pendingBag={fingerprint,tag:proposed.tag_number};
  }
  body.tag_number=pendingBag.tag;
  const result=await api('/tickets/'+ticket+'/baggage',{method:'POST',body});
  pendingBag=null;
  el('bag-tag').textContent='Bag '+result.baggage.bag_number+' · Tag '+result.baggage.tag_number+' · '+
    result.baggage.weight_lb+' lb · Overweight fee assessed: '+money(result.baggage.overweight_fee);
});
handle('delay-button','click',async()=>{
  const f=(await api('/flights/'+el('operations-flight-id').value)).flight;
  const later=(v)=>new Date(Date.parse(v)+30*60*1000).toISOString().slice(0,19)+'Z';
  el('new-departure').value=later(f.departure_time);el('new-arrival').value=later(f.arrival_time);
  el('flight-status').value='Delayed';
});
handle('update-form','submit',async()=>{
  const f=fields(el('update-form')),id=f.flight_id;delete f.flight_id;
  for (const key of Object.keys(f)) if(f[key]==='') delete f[key];
  await api('/flights/'+id,{method:'PATCH',body:f});
});
handle('reports-button','click',async()=>api('/reports/flights'));
handle('routes-button','click',async()=>api('/reports/routes?min_tickets=1'));
(async()=>{try {await api('/session',{quiet:true});await searchFlights();}
  catch(error) {el('response-status').textContent=error.message;el('response-status').className='error';}})();

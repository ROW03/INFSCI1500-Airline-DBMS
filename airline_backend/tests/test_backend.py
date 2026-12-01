from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
import secrets
from threading import Barrier
import pytest
import pymysql
from werkzeug.security import check_password_hash
from airline import services
from airline.db import connect, execute, get_db, query, transaction
from manage import apply_integrity_fixes, data_issues, schema_issues, statements, ROOT, EXTRA_TRIGGERS
from conftest import API


def payload(*seats, flight_id=1):
    return {'flight_id':flight_id,'passengers':[{'first_name':'Alex','last_name':'Rivera',
        'date_of_birth':'2000-01-01','seat_number':seat} for seat in (seats or ('1A',))]}


def reserve(customer, *seats, flight_id=1):
    r=customer.request('POST','/api/bookings',payload(*seats,flight_id=flight_id))
    assert r.status_code==201,r.json
    return r.json['booking']


def pay(customer,b):
    r=customer.request('POST',f"/api/bookings/{b['confirmation_code']}/payments",{'method':'Credit Card'})
    assert r.status_code in (200,201),r.json
    return r.json['booking']


def checked(customer,staff):
    b=pay(customer,reserve(customer))
    tid=b['tickets'][0]['ticket_id']
    r=staff['checkin'].request('POST',f'/api/tickets/{tid}/check-in',{})
    assert r.status_code==200,r.json
    return b,tid


def bag(agent,tid,pounds,tag=None):
    return agent.request('POST',f'/api/tickets/{tid}/baggage',
        {'weight_lb':pounds,'tag_number':tag or secrets.token_hex(5).upper()})


def test_actual_carly_schema_and_read_endpoints(app,api):
    with app.app_context():
        assert schema_issues()==[]
        assert data_issues()==[]
        cols={x['COLUMN_NAME'] for x in query("SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='booking'")}
        assert cols=={'booking_id','confirmation_code','customer_id','booking_time'}
    assert api.client.get('/').status_code==200
    assert api.client.get('/static/demo.js').status_code==200
    assert api.client.get('/api/health').json['schema']=='Carly'
    assert len(api.client.get('/api/airports').json['airports'])==4
    assert len(api.client.get('/api/flights').json['flights'])==3
    f=api.client.get('/api/flights/1').json['flight']
    assert f['base_price']=='159.00' and f['status']=='On Time' and f['seats_available']==4
    assert api.client.get('/api/flights/999').status_code==404


def test_search_city_airport_and_utc_date(api):
    flight=api.client.get('/api/flights/1').json['flight']
    day=flight['departure_time'][:10]
    rows=api.client.get('/api/flights',query_string={'origin':'Pittsburgh','destination':'JFK','date':day}).json['flights']
    assert len(rows)==1 and rows[0]['flight_id']==1
    assert api.client.get('/api/flights?origin=NOTANOTHER CITY').json['flights']==[]
    assert api.client.get('/api/flights?unexpected=1').status_code==400


@pytest.mark.parametrize('value',['2026-02-30','20261201','not-a-date','9999-12-31'])
def test_invalid_search_dates(api,value):
    assert api.client.get('/api/flights',query_string={'date':value}).status_code==400


def test_register_hash_login_logout_and_private_booking(app,api,customer):
    b=reserve(customer)
    data={'first_name':'Jamie','last_name':'Park','email':'JAMIE@example.com',
          'date_of_birth':'2001-05-12','password':'AnotherDemo2026!','phone':'555-0101'}
    r=api.request('POST','/api/auth/register',data)
    assert r.status_code==201 and r.json['user']['email']=='jamie@example.com'
    assert 'password_hash' not in str(r.json)
    assert api.client.get('/api/bookings/'+b['confirmation_code']).status_code==404
    with app.app_context():
        row=query('SELECT * FROM customer WHERE email=%s',('jamie@example.com',),one=True)
        assert row['password_hash']!=data['password'] and check_password_hash(row['password_hash'],data['password'])
    assert api.request('POST','/api/auth/register',data).status_code==409
    assert api.request('POST','/api/auth/logout',{}).status_code==200
    assert api.client.get('/api/session').json['user'] is None
    assert api.client.get('/api/bookings/'+b['confirmation_code']).status_code==401
    assert api.request('POST','/api/auth/login',{'account_type':'customer','email':data['email'],'password':'wrong'}).status_code==401
    assert api.request('POST','/api/auth/login',{'account_type':'customer','email':data['email'],'password':data['password']}).status_code==200


@pytest.mark.parametrize('field,value', [('date_of_birth','2099-01-01'),('date_of_birth','2001-02-30'),
    ('date_of_birth',None),('password','short'),('email','bad'),('first_name',''),('phone','1'*21)])
def test_invalid_registration(api,field,value):
    data={'first_name':'Jamie','last_name':'Park','email':'jamie@example.com','date_of_birth':'2001-05-12','password':'AnotherDemo2026!'}
    data[field]=value
    assert api.request('POST','/api/auth/register',data).status_code==400


def test_csrf_authentication_and_staff_roles(api,customer,staff):
    assert api.client.post('/api/auth/login',json={}).status_code==403
    assert api.client.post('/api/auth/login',json={},headers={'X-CSRF-Token':'é'}).status_code==403
    assert api.request('POST','/api/bookings',payload()).status_code==401
    assert customer.request('PATCH','/api/flights/1',{'status':'Delayed'}).status_code==403
    assert staff['checkin'].request('PATCH','/api/flights/1',{'status':'Delayed'}).status_code==403
    assert staff['dispatcher'].request('POST','/api/tickets/1/check-in',{}).status_code==403
    assert staff['admin'].request('PATCH','/api/flights/1',{'status':'Delayed'}).status_code==200
    assert staff['admin'].client.get('/api/reports/flights').status_code==200


def test_group_booking_six_character_code_and_derived_status(app,customer):
    b=reserve(customer,'1A','1C')
    assert len(b['confirmation_code'])==6 and len(b['tickets'])==2
    assert b['payment_status']=='UNPAID' and b['total_price']=='318.00'
    assert b['tickets'][0]['passenger_dob']=='2000-01-01'
    f=customer.client.get('/api/flights/1').json['flight']
    assert f['seats_reserved']==2 and f['seats_available']==2
    with app.app_context():
        assert query('SELECT COUNT(*) AS n FROM booking',one=True)['n']==1
        assert query('SELECT COUNT(*) AS n FROM ticket',one=True)['n']==2


@pytest.mark.parametrize('change', ['missing_dob','future_dob','bool_id','empty_people','too_many','extra_field','empty_name'])
def test_invalid_booking_payload(customer,change):
    p=payload()
    if change=='missing_dob': del p['passengers'][0]['date_of_birth']
    elif change=='future_dob': p['passengers'][0]['date_of_birth']='2099-01-01'
    elif change=='bool_id': p['flight_id']=True
    elif change=='empty_people': p['passengers']=[]
    elif change=='too_many': p['passengers']=p['passengers']*21
    elif change=='extra_field': p['customer_id']=999
    elif change=='empty_name': p['passengers'][0]['first_name']=' '
    assert customer.request('POST','/api/bookings',p).status_code==400


def test_duplicate_seat_invalid_seat_and_full_flight(customer):
    assert customer.request('POST','/api/bookings',payload('1A','1A')).status_code==409
    assert customer.request('POST','/api/bookings',payload('99Z')).status_code==409
    reserve(customer,'1A')
    assert customer.request('POST','/api/bookings',payload('1A')).status_code==409
    reserve(customer,'1C','2A','2C')
    f=customer.client.get('/api/flights/1').json['flight']
    assert f['is_full'] and not f['bookable'] and f['seats_available']==0
    assert customer.request('POST','/api/bookings',payload('1A')).status_code==409


def test_payment_amount_from_database_retry_and_no_card_collection(app,customer):
    b=reserve(customer,'1A','1C')
    path='/api/bookings/'+b['confirmation_code']+'/payments'
    assert customer.request('POST',path,{'method':'Credit Card','amount':'0.01'}).status_code==400
    assert customer.request('POST',path,{'method':'SIMULATED'}).status_code==400
    r=customer.request('POST',path,{'method':'Debit Card'})
    assert r.status_code==201 and r.json['booking']['payment']['amount']=='318.00'
    r2=customer.request('POST',path,{'method':'Debit Card'})
    assert r2.status_code==200 and r2.json['replayed']
    with app.app_context():
        assert query('SELECT COUNT(*) AS n FROM payment',one=True)['n']==1


def test_unpaid_cancel_releases_seat_paid_cancel_rejected(customer):
    b=reserve(customer)
    path='/api/bookings/'+b['confirmation_code']
    assert customer.request('DELETE',path).status_code==200
    assert customer.client.get(path).status_code==404
    b=pay(customer,reserve(customer))
    assert customer.request('DELETE','/api/bookings/'+b['confirmation_code']).status_code==409


def test_unpaid_reservation_does_not_silently_expire(app,customer):
    reserve(customer)
    clock=app.config['NOW']()
    app.config['NOW']=lambda:clock+timedelta(minutes=16)
    seats=customer.client.get('/api/flights/1/seats').json['seats']
    assert next(s for s in seats if s['seat_number']=='1A')['available'] is False


def test_lookup_paid_checkin_and_repeat(customer,staff):
    b=reserve(customer)
    tid=b['tickets'][0]['ticket_id']
    path=f'/api/tickets/{tid}/check-in'
    assert staff['checkin'].request('POST',path,{}).status_code==409
    pay(customer,b)
    lookup='/api/employee/bookings/lookup'
    assert staff['checkin'].request('POST',lookup,{'confirmation_code':b['confirmation_code'],'last_name':'Wrong'}).status_code==404
    assert staff['checkin'].request('POST',lookup,{'confirmation_code':b['confirmation_code'],'last_name':'rivera'}).status_code==200
    first=staff['checkin'].request('POST',path,{})
    second=staff['checkin'].request('POST',path,{})
    assert first.status_code==second.status_code==200
    assert first.json['ticket']['check_in_time']==second.json['ticket']['check_in_time']
    assert first.json['ticket']['checked_in_by'] is not None


def test_baggage_requires_checkin_boundaries_and_two_bag_limit(customer,staff):
    b=pay(customer,reserve(customer)); tid=b['tickets'][0]['ticket_id']
    assert bag(staff['checkin'],tid,'10.00').status_code==409
    staff['checkin'].request('POST',f'/api/tickets/{tid}/check-in',{})
    first=bag(staff['checkin'],tid,'50.00')
    second=bag(staff['checkin'],tid,'50.01')
    assert first.status_code==second.status_code==201
    assert first.json['baggage']['overweight_fee']=='0.00'
    assert second.json['baggage']['overweight_fee']=='50.00'
    assert first.json['baggage']['tag_number']!=second.json['baggage']['tag_number']
    assert bag(staff['checkin'],tid,'20.00').status_code==409


@pytest.mark.parametrize('value',[0,-1,'NaN','Infinity',True,None,'abc','1.001','100.01','999.99'])
def test_invalid_baggage_weights(customer,staff,value):
    b,tid=checked(customer,staff)
    assert bag(staff['checkin'],tid,value).status_code==400


@pytest.mark.parametrize('value',['0.01','100.00'])
def test_minimum_and_maximum_bag_weights(customer,staff,value):
    b,tid=checked(customer,staff)
    assert bag(staff['checkin'],tid,value).status_code==201


def test_bag_tag_retries_and_conflicts(app,customer,staff):
    b,tid=checked(customer,staff)
    generated=staff['checkin'].client.get('/api/baggage/tag').json['tag_number']
    assert len(generated)==10
    first=bag(staff['checkin'],tid,'45.00',generated)
    second=bag(staff['checkin'],tid,'45.00',generated)
    assert first.status_code==201 and second.status_code==200 and second.json['replayed']
    assert first.json['baggage']['bag_id']==second.json['baggage']['bag_id']
    assert bag(staff['checkin'],tid,'46.00',generated).status_code==409
    assert bag(staff['checkin'],tid,'45.00','bad-tag').status_code==400
    with app.app_context(): assert query('SELECT COUNT(*) AS n FROM baggage',one=True)['n']==1


def test_flight_update_offsets_gate_and_updater(app,staff):
    old=staff['dispatcher'].client.get('/api/flights/1').json['flight']
    day=old['departure_time'][:10]
    r=staff['dispatcher'].request('PATCH','/api/flights/1',{'status':'Delayed','departure_gate':'B9',
        'departure_time':day+'T10:30:00-04:00','arrival_time':day+'T16:00:00Z'})
    assert r.status_code==200,r.json
    assert r.json['flight']['departure_time']==day+'T14:30:00Z'
    assert r.json['flight']['updated_by'] is not None
    assert staff['dispatcher'].client.get('/api/flights/1').json['flight']['departure_gate']=='B9'


@pytest.mark.parametrize('data',[{}, {'status':'DELAYED'}, {'departure_gate':'TOOLONG'},
    {'departure_time':'2026-12-07T15:00:00'}, {'airplane_id':2}, {'arrival_time':'2000-01-01T00:00:00Z'}])
def test_invalid_flight_updates(staff,data):
    assert staff['dispatcher'].request('PATCH','/api/flights/1',data).status_code==400


def test_closed_flight_and_status_transitions(customer,staff):
    b=reserve(customer)
    assert staff['dispatcher'].request('PATCH','/api/flights/1',{'status':'Cancelled'}).status_code==200
    assert customer.request('POST','/api/bookings',payload('1C')).status_code==409
    assert customer.request('POST','/api/bookings/'+b['confirmation_code']+'/payments',{'method':'Credit Card'}).status_code==409
    assert staff['dispatcher'].request('PATCH','/api/flights/1',{'status':'On Time'}).status_code==409
    assert staff['dispatcher'].request('PATCH','/api/flights/2',{'status':'Departed'}).status_code==200
    assert staff['dispatcher'].request('PATCH','/api/flights/2',{'status':'Arrived'}).status_code==200


def test_past_departure_and_zero_fare_rejected(app,customer):
    with app.app_context():
        clock=app.config['NOW']()
        execute('UPDATE flight SET departure_time=%s,arrival_time=%s WHERE flight_id=1',
                (clock-timedelta(hours=2),clock-timedelta(hours=1)))
        execute('UPDATE flight SET base_price=0 WHERE flight_id=2')
    assert customer.request('POST','/api/bookings',payload()).status_code==409
    assert customer.request('POST','/api/bookings',payload(flight_id=2)).status_code==409


def test_reports_count_paid_tickets_once_and_compute_fees(customer,staff):
    b,tid=checked(customer,staff)
    bag(staff['checkin'],tid,'50.00'); bag(staff['checkin'],tid,'50.01')
    reserve(customer,'1C')  # Unpaid reservations occupy seats but are not ticket sales.
    rows=staff['dispatcher'].client.get('/api/reports/flights').json['flights']
    f=next(x for x in rows if x['flight_id']==1)
    assert f['tickets_sold']==1 and Decimal(f['fare_revenue'])==Decimal('159.00')
    assert f['bag_count']==2 and Decimal(f['total_weight_lb'])==Decimal('100.01')
    assert Decimal(f['overweight_fees_assessed'])==Decimal('50.00')
    routes=staff['dispatcher'].client.get('/api/reports/routes?min_tickets=1').json['routes']
    assert len(routes)==1 and Decimal(routes[0]['average_ticket_price'])==Decimal('159.00')
    assert staff['dispatcher'].client.get('/api/reports/routes?min_tickets=2').json['routes']==[]
    assert staff['dispatcher'].client.get('/api/reports/routes?min_tickets=-1').status_code==400


def test_sql_input_is_data_and_group_failure_rolls_back(app,customer,monkeypatch):
    p=payload('1A','1C'); p['passengers'][0]['last_name']="O'Neil; DROP TABLE ticket; --"
    original=services.execute
    seen=0
    def fail_second_ticket(sql,params=()):
        nonlocal seen
        if sql.startswith('INSERT INTO ticket'):
            seen+=1
            if seen==2: raise RuntimeError('Intentional test failure')
        return original(sql,params)
    monkeypatch.setattr(services,'execute',fail_second_ticket)
    assert customer.request('POST','/api/bookings',p).status_code==500
    with app.app_context():
        assert query('SELECT COUNT(*) AS n FROM booking',one=True)['n']==0
        assert query('SELECT COUNT(*) AS n FROM ticket',one=True)['n']==0
    monkeypatch.setattr(services,'execute',original)
    p['passengers']=p['passengers'][:1]
    result=customer.request('POST','/api/bookings',p)
    assert result.status_code==201 and result.json['booking']['tickets'][0]['passenger_last_name']==p['passengers'][0]['last_name']


def test_database_constraints_and_update_guards(app,customer,staff):
    b,tid=checked(customer,staff)
    bag(staff['checkin'],tid,'25.00')
    with app.app_context():
        t=query('SELECT * FROM ticket WHERE ticket_id=%s',(tid,),one=True)
        wrong=query('SELECT seat_id FROM seat WHERE airplane_id=2 LIMIT 1',one=True)['seat_id']
        with pytest.raises(pymysql.MySQLError):
            execute('''INSERT INTO ticket (booking_id,flight_id,seat_id,passenger_first_name,passenger_last_name,passenger_dob,price_paid)
                       VALUES (%s,1,%s,'Wrong','Plane','2000-01-01',159)''',(b['booking_id'],wrong))
        with pytest.raises(pymysql.MySQLError):
            execute('UPDATE ticket SET seat_id=%s WHERE ticket_id=%s',(wrong,tid))
        with pytest.raises(pymysql.MySQLError): execute('UPDATE flight SET airplane_id=2 WHERE flight_id=1')
        with pytest.raises(pymysql.MySQLError): execute('UPDATE seat SET airplane_id=2 WHERE seat_id=%s',(t['seat_id'],))
        with pytest.raises(pymysql.MySQLError): execute('UPDATE ticket SET check_in_time=NULL,checked_in_by=NULL WHERE ticket_id=%s',(tid,))
        with pytest.raises(pymysql.MySQLError):
            execute("INSERT INTO payment (booking_id,amount,method) VALUES (%s,159,'Credit Card')",(b['booking_id'],))
        with pytest.raises(pymysql.MySQLError):
            execute("INSERT INTO booking (confirmation_code,customer_id) VALUES ('BADFK1',2147483647)")


def test_trigger_errors_become_conflicts(app,customer,staff,monkeypatch):
    b,tid=checked(customer,staff)
    original=services.execute
    def database_rule(sql,params=()):
        if sql.startswith('INSERT INTO baggage'):
            raise pymysql.OperationalError(1644,'Maximum of 2 checked bags per ticket')
        return original(sql,params)
    monkeypatch.setattr(services,'execute',database_rule)
    r=bag(staff['checkin'],tid,'20.00')
    assert r.status_code==409 and r.json['error']['code']=='DATABASE_RULE'


def race(app,account,action):
    barrier=Barrier(2)
    def worker(i):
        client=API(app).login(account)
        barrier.wait(timeout=10)
        return action(client,i)
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(worker,[0,1]))


def test_concurrent_last_seat(app,customer):
    reserve(customer,'1A','1C','2A')
    responses=race(app,'customer',lambda c,i:c.request('POST','/api/bookings',payload('2C')))
    assert sorted(r.status_code for r in responses)==[201,409]
    with app.app_context(): assert query('SELECT COUNT(*) AS n FROM ticket WHERE flight_id=1',one=True)['n']==4


def test_concurrent_payment_retry(app,customer):
    b=reserve(customer)
    path='/api/bookings/'+b['confirmation_code']+'/payments'
    responses=race(app,'customer',lambda c,i:c.request('POST',path,{'method':'Credit Card'}))
    assert sorted(r.status_code for r in responses)==[200,201]
    with app.app_context(): assert query('SELECT COUNT(*) AS n FROM payment',one=True)['n']==1


def test_concurrent_third_bag(app,customer,staff):
    b,tid=checked(customer,staff);bag(staff['checkin'],tid,'20.00')
    responses=race(app,'checkin',lambda c,i:bag(c,tid,'21.00'))
    assert sorted(r.status_code for r in responses)==[201,409]
    with app.app_context(): assert query('SELECT COUNT(*) AS n FROM baggage WHERE ticket_id=%s',(tid,),one=True)['n']==2


def test_direct_sql_baggage_race_with_old_repeatable_read_snapshot(app,customer,staff):
    b,tid=checked(customer,staff);bag(staff['checkin'],tid,'20.00')
    with app.app_context(): employee=query("SELECT employee_id FROM employee WHERE email='checkin@demo.example'",one=True)['employee_id']
    barrier=Barrier(2)
    def worker(i):
        c=connect(app.config)
        try:
            with c.cursor() as cur:
                cur.execute('SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                c.begin()
                cur.execute('SELECT COUNT(*) FROM baggage WHERE ticket_id=%s',(tid,))
                cur.fetchall()  # Both transactions see the original one-bag snapshot.
                barrier.wait(timeout=10)
                cur.execute('INSERT INTO baggage (ticket_id,tag_number,weight_lb,handled_by) VALUES (%s,%s,20,%s)',
                            (tid,secrets.token_hex(5).upper(),employee))
            c.commit();return 'created'
        except pymysql.MySQLError:
            c.rollback();return 'rejected'
        finally:c.close()
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(worker,[0,1]))
    assert sorted(results)==['created','rejected']
    with app.app_context(): assert query('SELECT COUNT(*) AS n FROM baggage WHERE ticket_id=%s',(tid,),one=True)['n']==2


def test_integrity_patch_refuses_conflicting_data_without_deleting_it(app,customer):
    b=pay(customer,reserve(customer))
    with app.app_context():
        execute('ALTER TABLE payment DROP INDEX uq_payment_booking')
        try:
            duplicate=execute("INSERT INTO payment (booking_id,amount,method) VALUES (%s,159,'Credit Card')",(b['booking_id'],))
            with pytest.raises(RuntimeError,match='Multiple payments'):
                apply_integrity_fixes()
            assert query('SELECT COUNT(*) AS n FROM payment',one=True)['n']==2
            execute('DELETE FROM payment WHERE payment_id=%s',(duplicate,))
        finally:
            execute('ALTER TABLE payment ADD CONSTRAINT uq_payment_booking UNIQUE (booking_id)')


def test_malformed_requests_and_unknown_routes(api,customer):
    assert api.client.get('/api/not-a-route').status_code==404
    assert customer.client.post('/api/bookings',data='{',content_type='application/json',headers={'X-CSRF-Token':customer.csrf}).status_code==400
    assert customer.client.post('/api/bookings',data='plain',headers={'X-CSRF-Token':customer.csrf}).status_code==415
    assert customer.request('POST','/api/bookings',[]).status_code==400


def test_existing_carly_records_survive_integrity_migration_and_repeat(app,customer,staff):
    b,tid=checked(customer,staff)
    bag(staff['checkin'],tid,'30.00');bag(staff['checkin'],tid,'60.00')
    with app.app_context():
        # Reproduce an existing database with Carly's original columns/triggers.
        for name in EXTRA_TRIGGERS | {'trg_baggage_rules','trg_ticket_seat_matches_plane'}:
            execute('DROP TRIGGER '+name)
        execute('ALTER TABLE baggage DROP CHECK ck_baggage_number, DROP INDEX uq_ticket_bag_number, DROP COLUMN bag_number')
        execute('ALTER TABLE payment DROP INDEX uq_payment_booking')
        for statement in statements(ROOT/'sql/schema.sql'):
            if statement.startswith('CREATE TRIGGER'):
                execute(statement)
        before={table:query('SELECT * FROM '+table+' ORDER BY 1') for table in ['booking','ticket','payment','baggage']}
        apply_integrity_fixes()
        apply_integrity_fixes()  # Safe to rerun; no duplicate columns or data resets.
        assert schema_issues()==[]
        for table in before:
            after=query('SELECT * FROM '+table+' ORDER BY 1')
            if table=='baggage':
                assert [x.pop('bag_number') for x in after]==[1,2]
            assert before[table]==after


def test_bag_slot_can_be_reused_after_manual_bag_deletion(app,customer,staff):
    b,tid=checked(customer,staff)
    first=bag(staff['checkin'],tid,'30.00').json['baggage']
    bag(staff['checkin'],tid,'35.00')
    with app.app_context(): execute('DELETE FROM baggage WHERE bag_id=%s',(first['bag_id'],))
    r=bag(staff['checkin'],tid,'40.00')
    assert r.status_code==201 and r.json['baggage']['bag_number']==1

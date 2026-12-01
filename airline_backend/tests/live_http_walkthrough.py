"""Run against a prepared, disposable DEMO database/server; creates a paid booking.

python tests/live_http_walkthrough.py --base-url http://127.0.0.1:5000
Uses the bundled demo accounts. Does not clear any records. No browser required.
"""
import argparse
from datetime import datetime, timedelta
from decimal import Decimal
from http.cookiejar import CookieJar
import json
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url',default='http://127.0.0.1:5000')
    parser.add_argument('--flight-id',type=int,default=1)
    args=parser.parse_args()
    opener=build_opener(HTTPCookieProcessor(CookieJar()))
    csrf=''

    def call(path,method='GET',data=None):
        nonlocal csrf
        headers={}
        if data is not None: headers['Content-Type']='application/json'
        if method!='GET': headers['X-CSRF-Token']=csrf
        request=Request(args.base_url+path,method=method,headers=headers,
                        data=json.dumps(data).encode() if data is not None else None)
        try:
            with opener.open(request,timeout=15) as r: status,payload=r.status,json.loads(r.read())
        except HTTPError as e: status,payload=e.code,json.loads(e.read())
        if 'csrf_token' in payload: csrf=payload['csrf_token']
        return status,payload

    def login(account):
        code,data=call('/api/auth/login','POST',{'account_type':'customer' if account=='customer' else 'employee',
                     'email':account+'@demo.example','password':'DemoAirline2026!'})
        assert code==200,(code,data)

    assert call('/api/health')[0]==200
    assert call('/api/session')[0]==200
    for path,needle in [('/',b'Airline backend demonstration'),('/static/demo.js',b'fetch('),('/static/style.css',b'font-family')]:
        with opener.open(args.base_url+path) as r: assert r.status==200 and needle in r.read()
    print('PASS: health, HTML, JavaScript, CSS, and initial CSRF session')
    login('dispatcher')
    before=next(f for f in call('/api/reports/flights')[1]['flights'] if f['flight_id']==args.flight_id)
    login('customer')
    f=call('/api/flights/'+str(args.flight_id))[1]['flight']
    assert f['bookable'],'Choose a future flight with an available seat.'
    seats=call(f"/api/flights/{args.flight_id}/seats")[1]['seats']
    label=next(s['seat_number'] for s in seats if s['available'])
    payload={'flight_id':args.flight_id,'passengers':[{'first_name':'Alex','last_name':'Rivera',
             'date_of_birth':'2000-01-01','seat_number':label}]}
    code,data=call('/api/bookings','POST',payload)
    assert code==201,(code,data)
    b=data['booking'];confirmation=b['confirmation_code'];tid=b['tickets'][0]['ticket_id']
    assert len(confirmation)==6 and b['payment_status']=='UNPAID'
    code,data=call('/api/bookings/'+confirmation+'/payments','POST',{'method':'Credit Card'})
    assert code==201 and data['booking']['payment_status']=='PAID'
    assert Decimal(data['booking']['payment']['amount'])==Decimal(f['base_price'])
    assert call('/api/bookings/'+confirmation+'/payments','POST',{'method':'Credit Card'})[0]==200
    assert call('/api/bookings','POST',payload)[0]==409
    print('PASS: customer login, booking, server-priced payment, payment retry, occupied-seat rejection')
    login('checkin')
    assert call('/api/employee/bookings/lookup','POST',{'confirmation_code':confirmation,'last_name':'Rivera'})[0]==200
    assert call(f'/api/tickets/{tid}/check-in','POST',{})[0]==200
    tags=[]
    for pounds,fee in [('50.00','0.00'),('50.01','50.00')]:
        tag=call('/api/baggage/tag')[1]['tag_number'];tags.append(tag)
        body={'weight_lb':pounds,'tag_number':tag}
        code,data=call(f'/api/tickets/{tid}/baggage','POST',body)
        assert code==201 and data['baggage']['overweight_fee']==fee,(code,data)
        assert call(f'/api/tickets/{tid}/baggage','POST',body)[0]==200
    assert tags[0]!=tags[1]
    assert call(f'/api/tickets/{tid}/baggage','POST',{'weight_lb':'20.00','tag_number':call('/api/baggage/tag')[1]['tag_number']})[0]==409
    print('PASS: employee login, lookup, check-in, bag tags, 50.00/50.01 boundary, safe bag retry, third-bag rejection')
    login('dispatcher')
    later=lambda value:(datetime.fromisoformat(value.replace('Z','+00:00'))+timedelta(minutes=30)).isoformat().replace('+00:00','Z')
    change={'status':'Delayed','departure_gate':'B9','departure_time':later(f['departure_time']),'arrival_time':later(f['arrival_time'])}
    code,data=call(f'/api/flights/{args.flight_id}','PATCH',change)
    assert code==200 and data['flight']['updated_by'] is not None,(code,data)
    updated=call(f'/api/flights/{args.flight_id}')[1]['flight']
    assert updated['status']=='Delayed' and updated['departure_gate']=='B9' and updated['departure_time']==change['departure_time']
    after=next(x for x in call('/api/reports/flights')[1]['flights'] if x['flight_id']==args.flight_id)
    assert after['tickets_sold']==before['tickets_sold']+1
    assert after['bag_count']==before['bag_count']+2
    assert Decimal(after['fare_revenue'])-Decimal(before['fare_revenue'])==Decimal(f['base_price'])
    assert Decimal(after['total_weight_lb'])-Decimal(before['total_weight_lb'])==Decimal('100.01')
    assert call('/api/reports/routes?min_tickets=1')[0]==200
    assert call('/api/auth/logout','POST',{})[0]==200
    assert call('/api/reports/flights')[0]==401
    print('PASS: dispatcher login, UTC schedule/gate updates, updater ID, paid sales, baggage aggregation, logout')
    print('Completed live HTTP walkthrough. Created demonstration confirmation:',confirmation)
    print('This verifies HTTP behavior; it does not execute the browser JavaScript or certify visual layout.')


if __name__=='__main__':main()

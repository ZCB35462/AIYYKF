"""Paid-eval reservations in integer micro-CNY; separate from application state."""
import json
import uuid
from decimal import Decimal, ROUND_CEILING

from ..core.state_db import state_connection


class SpendStopped(RuntimeError):
    pass


def micro(value):
    amount=Decimal(str(value))
    if not amount.is_finite() or amount<0:
        raise SpendStopped('invalid price or cap')
    return int((amount*1000000).to_integral_value(rounding=ROUND_CEILING))


def count(value):
    if type(value) is not int or value<0:
        raise SpendStopped('invalid token count')
    return value


class SpendLedger:
    def __init__(self,path,*,cap_cny,input_per_million,output_per_million,model):
        self.path=path
        self.cap=micro(cap_cny)
        self.input_rate=micro(input_per_million)
        self.output_rate=micro(output_per_million)
        self.model=model
        if min(self.cap,self.input_rate,self.output_rate)<=0 or not model:
            raise SpendStopped('positive cap, prices and model required')
        config=json.dumps([self.cap,self.input_rate,self.output_rate,model])
        with state_connection(path,write=True) as conn:
            conn.execute('CREATE TABLE IF NOT EXISTS spend_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
            conn.execute('''CREATE TABLE IF NOT EXISTS spend_attempts(
                attempt_id TEXT PRIMARY KEY,state TEXT NOT NULL,input_limit INTEGER NOT NULL,
                output_limit INTEGER NOT NULL,reserved INTEGER NOT NULL,metered INTEGER,usage_json TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
            existing=conn.execute("SELECT value FROM spend_meta WHERE key='config'").fetchone()
            if existing and existing[0]!=config:
                raise SpendStopped('existing run cap/prices/model cannot change')
            conn.execute("INSERT OR IGNORE INTO spend_meta VALUES ('config',?)",(config,))

    def cost(self,input_tokens,output_tokens):
        numerator=count(input_tokens)*self.input_rate+count(output_tokens)*self.output_rate
        return (numerator+999999)//1000000

    def reserve(self,input_limit,output_limit):
        amount=self.cost(input_limit,output_limit)
        if input_limit<=0 or output_limit<=0:
            raise SpendStopped('positive token ceilings required')
        with state_connection(self.path,write=True) as conn:
            if conn.execute("SELECT 1 FROM spend_meta WHERE key='frozen'").fetchone():
                raise SpendStopped('run frozen: unknown or invalid billing')
            used=conn.execute("SELECT coalesce(sum(CASE WHEN state='settled' THEN metered ELSE reserved END),0) FROM spend_attempts").fetchone()[0]
            if used+amount>self.cap:
                raise SpendStopped('budget exhausted before request')
            attempt=uuid.uuid4().hex
            conn.execute("INSERT INTO spend_attempts(attempt_id,state,input_limit,output_limit,reserved) VALUES (?,'reserved',?,?,?)",(attempt,input_limit,output_limit,amount))
        return attempt

    def unknown(self,attempt):
        with state_connection(self.path,write=True) as conn:
            conn.execute("UPDATE spend_attempts SET state='unknown' WHERE attempt_id=? AND state='reserved'",(attempt,))
            conn.execute("INSERT OR REPLACE INTO spend_meta VALUES ('frozen','unknown_charge')")

    def settle(self,attempt,usage):
        reason=None
        with state_connection(self.path,write=True) as conn:
            row=conn.execute('SELECT * FROM spend_attempts WHERE attempt_id=?',(attempt,)).fetchone()
            if not row or row['state']!='reserved':
                raise SpendStopped('attempt missing or already settled')
            try:
                incoming=count(usage['prompt_tokens']);outgoing=count(usage['completion_tokens'])
                if incoming+outgoing<=0 or incoming>row['input_limit'] or outgoing>row['output_limit']:
                    raise SpendStopped('usage outside admitted ceilings')
                if 'total_tokens' in usage and count(usage['total_tokens'])!=incoming+outgoing:
                    raise SpendStopped('inconsistent usage')
                amount=self.cost(incoming,outgoing)
            except (KeyError,TypeError,SpendStopped):
                reason='unknown_or_invalid_usage'
                conn.execute("UPDATE spend_attempts SET state='unknown' WHERE attempt_id=?",(attempt,))
                conn.execute("INSERT OR REPLACE INTO spend_meta VALUES ('frozen',?)",(reason,))
            else:
                conn.execute("UPDATE spend_attempts SET state='settled',metered=?,usage_json=? WHERE attempt_id=?",(amount,json.dumps(usage),attempt))
        if reason:
            raise SpendStopped(reason)

    def summary(self):
        with state_connection(self.path) as conn:
            rows=conn.execute('SELECT state,reserved,metered FROM spend_attempts').fetchall()
            frozen=bool(conn.execute("SELECT 1 FROM spend_meta WHERE key='frozen'").fetchone())
        money=lambda amount:format(Decimal(amount)/Decimal(1000000),'f')
        return {'cap_cny':money(self.cap),'reserved_cny':money(sum(r['reserved'] for r in rows if r['state']!='settled')),
            'metered_upper_cny':money(sum(r['metered'] for r in rows if r['state']=='settled')),
            'unknown_attempts':sum(r['state']=='unknown' for r in rows),'attempts':len(rows),'frozen':frozen,
            'invoice_cost_status':'NOT_RECONCILED'}

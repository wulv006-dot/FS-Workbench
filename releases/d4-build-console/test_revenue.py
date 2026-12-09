import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import reconcile as r

class CompletedSales(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        r.init(self.db)
        self.addCleanup(self.db.close)
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file=Path(self.tmp.name)/'state.json'
        self.paid=r.epoch('2026-12-08 00:20:00')
        self.mid=str(r.MODEL_FLOOR+1)
        self.other=str(r.MODEL_FLOOR+2)
        self.file.write_text(json.dumps(dict(cartStarted='2026-12-07',receipts={
            'one/g'+self.mid:self.paid-10800,'two/g'+self.mid:self.paid-30,
            'old/g'+self.other:self.paid-10801})))
        self.order=dict(id=1,pay_status=1,status_format='已完成',paytime=r.stamp(self.paid),
            currency_code='GBP',currency_sign='£',rate='0.8',return_money='0',
            content=f'[Season 16 Softcore]☑ Helm - Crown #{self.mid} x 2 = ￡12.00, '
                    f'☑ Ring - Other #{self.other} x 1 = £100.00, ☑ Gems - Ruby x 1 = £99.00, '
                    f'[Eternal Softcore]☑ Helm - Crown #{self.mid} x 1 = £99.00,')

    def summary(self,api=None):
        self.db.execute('DROP TABLE IF EXISTS temp.cart_gear')
        return r.sale_summary(self.db,api,self.file,self.paid+100,[])['days']

    def test_line_extended_currency_mixed_order_and_refund(self):
        r.save_sale(self.db,self.order,self.paid)
        r.save_sale(self.db,self.order,self.paid)
        day=self.summary()['2026-12-08']
        self.assertEqual(day,dict(paid=1,complete=1,gearUsdCents=1500,amountPending=0))
        r.save_sale(self.db,dict(self.order,status_format='已退款'),self.paid)
        self.assertFalse(self.summary())

    def test_open_then_completed_unreadable_amount(self):
        r.save_sale(self.db,dict(self.order,status_format='处理中'),self.paid)
        self.assertEqual(self.summary()['2026-12-08']['complete'],0)
        for change in [dict(rate=0),dict(return_money='1.00'),dict(currency_sign='€'),
                       dict(content=self.order['content'].replace('￡12.00','£1,2.00'))]:
            r.save_sale(self.db,dict(self.order,**change),self.paid)
            self.assertEqual(self.summary()['2026-12-08']['amountPending'],1)

    def test_historical_backfill(self):
        self.db.execute('INSERT INTO listing_sales VALUES(?,?,?,?,?)',('1',self.mid,self.paid,'已完成',self.paid))
        self.assertEqual(self.summary()['2026-12-08']['amountPending'],1)
        with patch.object(r,'page',return_value=([self.order],1)) as fetch:
            self.assertEqual(self.summary(object())['2026-12-08']['gearUsdCents'],1500)
        fetch.assert_called_once()
        self.assertEqual(self.summary()['2026-12-08']['amountPending'],0)

if __name__=='__main__':
    unittest.main()

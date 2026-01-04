from odoo import models, fields, api, _
from odoo.exceptions import ValidationError

class ImportPayment(models.Model):
    _name = 'import.payment'
    _description = 'Import Payment Log'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'payment_date desc, id desc'

    # === GENERATE NOMOR OTOMATIS SAAT SAVE ===
    @api.model
    def create(self, vals):
        if vals.get('invoice_id'):
            invoice = self.env['import.invoice'].browse(vals['invoice_id'])
            
            # Cari pembayaran lain milik invoice INI saja
            existing_payments = self.search([('invoice_id', '=', invoice.id)])
            next_sequence = len(existing_payments) + 1
            
            # Format: NO_INV/PAY/01
            # zfill(2) artinya minimal 2 digit (01, 02, ... 10)
            vals['name'] = f"{invoice.name}/PAY/{str(next_sequence).zfill(2)}"
            
        return super(ImportPayment, self).create(vals)

    name = fields.Char(string='Nomor Referensi', readonly=True, copy=False, default='New')
    
    invoice_id = fields.Many2one('import.invoice', string='Invoice Import', 
                                 required=True, ondelete='cascade', 
                                 domain=[('state', '=', 'posted')])

    # Field Info dari Invoice (Biar enak dilihat di Tree View)
    partner_id = fields.Many2one(related='invoice_id.partner_id', string='Importir', store=True)
    supplier_id = fields.Many2one(related='invoice_id.supplier_id', string='Supplier', store=True)
    
    payment_date = fields.Date(string='Tanggal Bayar', required=True, default=fields.Date.context_today)
    amount = fields.Float(string='Jumlah Bayar', required=True, digits='Product Price')
    
    valuta_id = fields.Many2one(related='invoice_id.valuta_id', string='Mata Uang', store=True)
    
    memo = fields.Char(string='Memo / Catatan')
    evidence_file = fields.Binary(string='Bukti Transfer', attachment=True)
    evidence_filename = fields.Char(string='Nama File')
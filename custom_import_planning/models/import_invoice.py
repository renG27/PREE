from odoo import models, fields, api, _
from odoo.exceptions import UserError

class ImportInvoice(models.Model):
    _name = 'import.invoice'
    _description = 'Perekaman Invoice Import'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _rec_name = 'name'
    _order = 'invoice_date desc, id desc'

    # === HEADER: IDENTITAS DOKUMEN ===
    name = fields.Char(string='No. Invoice Supplier', required=True, tracking=True)
    
    # [ROBUST UPDATE] Party / PIC otomatis terisi User yang login
    user_id = fields.Many2one('res.users', string='Party / PIC', 
                              default=lambda self: self.env.user, 
                              tracking=True, 
                              readonly=True, 
                              help="Otomatis terisi user yang membuat dokumen.")

    # [ROBUST UPDATE] Referensi Internal
    internal_ref = fields.Char(string='No. Ref Internal', 
                               help="Misal: No. Inv Jual atau Referensi Booking")

    partner_id = fields.Many2one('import.partner', string='Importir', 
                                 domain=[('type', '=', 'importir')], 
                                 required=True, tracking=True)
    
    supplier_id = fields.Many2one('import.partner', string='Supplier', 
                                  domain=[('type', '=', 'supplier')], 
                                  required=True, tracking=True)
    
    invoice_date = fields.Date(string='Tanggal Invoice', required=True, default=fields.Date.context_today)
    due_date = fields.Date(string='Jatuh Tempo')
    
    # [ROBUST UPDATE] Field Faktur Pajak & Syarat Bayar
    tax_invoice_number = fields.Char(string='No. Faktur Pajak', tracking=True)
    tax_invoice_date = fields.Date(string='Tgl Faktur Pajak')
    
    # Menggunakan import.reference agar tidak perlu install modul accounting, tapi tetap dropdown
    payment_term_id = fields.Many2one('import.reference', string='Syarat Pembayaran',
                                      domain=[('category', '=', 'payment_term')],
                                      help="Pilih termin: Cash, 15 Hari, 30 Hari, dll.")
    
    manual_paid_date = fields.Date(string='Tgl Lunas (Manual)', 
                                   help="Hanya sebagai catatan referensi kapan nota fisik dianggap lunas.")

    # === MENGGUNAKAN MASTER VALUTA SENDIRI ===
    valuta_id = fields.Many2one('import.reference', string='Mata Uang', 
                                domain=[('category', '=', 'valuta')],
                                required=True,
                                help="Mata Uang sesuai Master Data Valuta.")

    # === LINK INTEGRASI (JEMBATAN KE SISTEM LAIN) ===
    request_id = fields.Many2one('import.request', string='Terkait VO', 
                                 readonly=True, copy=False,
                                 help="Otomatis terisi jika invoice ini dipilih di dokumen VO.")

    # === STATUS LIFECYCLE ===
    state = fields.Selection([
        ('draft', 'Draft'),
        ('posted', 'Posted'),
        ('cancel', 'Cancelled'),
    ], string='Status', default='draft', tracking=True)

    # === PEMBAYARAN & KALKULASI ===
    payment_ids = fields.One2many('import.payment', 'invoice_id', string='Riwayat Pembayaran')
    
    amount_paid = fields.Float(string='Sudah Dibayar', compute='_compute_payment_status', store=True, digits='Product Price')
    amount_residual = fields.Float(string='Sisa Tagihan', compute='_compute_payment_status', store=True, digits='Product Price')

    payment_state = fields.Selection([
        ('not_paid', 'Belum Lunas'),
        ('in_payment', 'Proses Bayar'), # Partial
        ('paid', 'Lunas'),
    ], string='Status Bayar', compute='_compute_payment_status', store=True, default='not_paid', tracking=True)

    # === DETAIL BARANG ===
    line_ids = fields.One2many('import.invoice.line', 'invoice_id', string='Detail Barang')
    
    # === TOTAL UANG (Fields Baru untuk Logika Pajak) ===
    amount_untaxed = fields.Float(string='Total DPP', compute='_compute_totals', store=True, digits='Product Price')
    amount_tax = fields.Float(string='Total PPN', compute='_compute_totals', store=True, digits='Product Price')
    amount_total = fields.Float(string='Grand Total', compute='_compute_totals', store=True, digits='Product Price')

    # =========================================================
    # COMPUTE METHODS
    # =========================================================
    @api.depends('line_ids.price_total', 'line_ids.price_tax_amount', 'line_ids.price_subtotal_no_tax')
    def _compute_totals(self):
        for rec in self:
            # [ROBUST] Sum dari kolom-kolom baru di line
            untaxed = sum(rec.line_ids.mapped('price_subtotal_no_tax'))
            tax = sum(rec.line_ids.mapped('price_tax_amount'))
            
            rec.amount_untaxed = untaxed
            rec.amount_tax = tax
            rec.amount_total = untaxed + tax

    @api.depends('amount_total', 'payment_ids.amount')
    def _compute_payment_status(self):
        """
        Hitung total pembayaran dan tentukan status Lunas/Belum.
        """
        for rec in self:
            total_paid = sum(rec.payment_ids.mapped('amount'))
            
            rec.amount_paid = total_paid
            rec.amount_residual = rec.amount_total - total_paid

            # Logic Status dengan toleransi rounding
            if rec.state == 'posted' and rec.amount_total > 0 and rec.amount_residual <= 0.01:
                rec.payment_state = 'paid'
            elif total_paid > 0:
                rec.payment_state = 'in_payment'
            else:
                rec.payment_state = 'not_paid'

    # =========================================================
    # ACTIONS (BUTTONS)
    # =========================================================
    def action_post(self):
        for rec in self:
            if not rec.line_ids:
                raise UserError("Mohon isi detail barang terlebih dahulu.")
            rec.state = 'posted'

    def action_draft(self):
        for rec in self:
            if rec.request_id:
                raise UserError("Tidak bisa reset ke Draft karena Invoice ini sudah dipakai di VO.\n"
                                "Mohon putuskan hubungan di dokumen VO terlebih dahulu.")
            rec.state = 'draft'

    def action_cancel(self):
        for rec in self:
            if rec.request_id:
                raise UserError("Tidak bisa Cancel karena Invoice ini sudah dipakai di VO.")
            rec.state = 'cancel'

    # --- SMART BUTTONS & PAYMENT ---
    
    def action_view_vo(self):
        self.ensure_one()
        if not self.request_id:
            return
        return {
            'name': 'Related VO',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request',
            'view_mode': 'form',
            'res_id': self.request_id.id,
        }

    def action_view_payments(self):
        self.ensure_one()
        return {
            'name': 'Riwayat Pembayaran',
            'type': 'ir.actions.act_window',
            'res_model': 'import.payment',
            'view_mode': 'tree,form',
            'domain': [('invoice_id', '=', self.id)],
            'context': {'default_invoice_id': self.id}
        }

    def action_register_payment(self):
        self.ensure_one()
        return {
            'name': 'Register Payment',
            'type': 'ir.actions.act_window',
            'res_model': 'import.payment',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_invoice_id': self.id,
                'default_amount': self.amount_residual,
                'default_valuta_id': self.valuta_id.id,
            }
        }


class ImportInvoiceLine(models.Model):
    _name = 'import.invoice.line'
    _description = 'Detail Barang Invoice'

    invoice_id = fields.Many2one('import.invoice', string='Invoice Ref', ondelete='cascade')
    
    # === DATA BARANG ===
    product_id = fields.Many2one('import.product', string='Produk', required=True)
    description = fields.Char(string='Deskripsi')
    hs_code = fields.Char(string='HS Code') 
    
    # === KUOTA CHECKER ===
    quota_detail_id = fields.Many2one('import.quota.detail', string='Alokasi Kuota')
    quota_header_name = fields.Char(related='quota_detail_id.quota_name', string='Gunakan PI', readonly=True)
    
    # === DATA KEUANGAN UTAMA ===
    quantity = fields.Float(string='Qty', required=True, default=1.0)
    uom_id = fields.Many2one('import.reference', string='Satuan', domain=[('category','=','uom')])
    
    valuta_id = fields.Many2one(related='invoice_id.valuta_id', string='Mata Uang')
    price_unit = fields.Float(string='Harga Satuan', required=True, digits='Product Price')

    # === [ROBUST UPDATE] PILIHAN PAJAK ===
    # Kita pakai Selection sederhana agar tidak perlu setting modul Accounting yang rumit
    tax_type = fields.Selection([
        ('ppn_11', 'PPN 11%'),
        ('ppn_12', 'PPN 12%'), # Jaga-jaga peraturan baru
        ('zero', '0% / Bebas'),
    ], string='Pajak', default='ppn_11', required=True)

    # === [ROBUST UPDATE] HASIL KALKULASI OTOMATIS ===
    # 1. DPP (Total Harga sebelum Pajak)
    price_subtotal_no_tax = fields.Float(string='Total DPP', compute='_compute_amounts', store=True, digits='Product Price')
    
    # 2. Nilai Pajak (Rupiah/Valuta)
    price_tax_amount = fields.Float(string='Nilai PPN', compute='_compute_amounts', store=True, digits='Product Price')
    
    # 3. Subtotal Baris (DPP + PPN)
    price_total = fields.Float(string='Subtotal', compute='_compute_amounts', store=True, digits='Product Price')

    @api.depends('quantity', 'price_unit', 'tax_type')
    def _compute_amounts(self):
        """
        Logic Robust: Menghitung DPP, PPN, dan Total Baris otomatis
        berdasarkan Qty, Harga, dan Jenis Pajak yang dipilih.
        """
        for line in self:
            # Hitung DPP
            dpp = line.quantity * line.price_unit
            line.price_subtotal_no_tax = dpp

            # Hitung PPN
            tax_rate = 0.0
            if line.tax_type == 'ppn_11':
                tax_rate = 0.11
            elif line.tax_type == 'ppn_12':
                tax_rate = 0.12
            # Jika 'zero' tax_rate tetap 0.0

            tax_nominal = dpp * tax_rate
            line.price_tax_amount = tax_nominal
            
            # Hitung Total Akhir Baris
            line.price_total = dpp + tax_nominal

    @api.onchange('product_id')
    def _onchange_product(self):
        if self.product_id:
            self.description = self.product_id.name
            self.hs_code = self.product_id.hs_code
            self.uom_id = self.product_id.uom_id

    # === TOMBOL CARI KUOTA ===
    def action_search_quota(self):
        self.ensure_one() 
        domain = [('hs_code', '=', self.hs_code), ('remaining_quota', '>', 0)]
        if self.invoice_id.partner_id:
            domain.append(('quota_id.partner_id', '=', self.invoice_id.partner_id.id))
        
        view_id = self.env.ref('custom_import_planning.view_import_quota_popup_tree').id
        
        return {
            'name': f'Pilih Kuota (HS: {self.hs_code or "?"})',
            'type': 'ir.actions.act_window',
            'res_model': 'import.quota.detail', 
            'view_mode': 'tree',
            'views': [(view_id, 'tree')],
            'target': 'new',
            'domain': domain,
            'context': {
                'active_line_id': self.id,      
                'active_model': 'import.invoice.line',
                'default_line_id': self.id
            } 
        }
from odoo import models, fields, api, _
from odoo.exceptions import UserError

def unique_list(seq):
    seen = set()
    return [x for x in seq if not (x in seen or seen.add(x))]

class ImportRequestLine(models.Model):
    _name = 'import.request.line'
    _description = 'Detail Barang Request (Multi-Line)'
    _order = 'sequence, id'

    request_id = fields.Many2one('import.request', string='Request Ref', required=True, ondelete='cascade')
    sequence = fields.Integer(string='Sequence', default=10)
    partner_id = fields.Many2one(related='request_id.partner_id', string='Importir', store=True, readonly=True)

    # =========================================================
    # KELOMPOK 1: IDENTITAS
    # =========================================================
    product_id = fields.Many2one('import.product', string='Produk', required=True)
    
    hs_code = fields.Char(string='HS Code', store=True) 
    description = fields.Char(string='Uraian Barang (BL)', store=True)
    brand = fields.Char(string='Merk/Brand', store=True)
    origin_country_id = fields.Many2one('res.country', string='Negara Asal')

    # =========================================================
    # ZONA 1: DATA INVOICE & INPUT UTAMA
    # =========================================================
    qty_invoice = fields.Float('Qty Invoice', required=True, default=1.0)
    uom_invoice_id = fields.Many2one('import.reference', string='Satuan Invoice', 
                                     domain=[('category', '=', 'uom')])
    price_unit = fields.Float('Harga Satuan')

    # =========================================================
    # ZONA 2: KONVERSI (HIDDEN ENGINE)
    # =========================================================
    # Field ini disembunyikan di XML, tapi tetap menyimpan referensi ID jika ada
    conversion_id = fields.Many2one('import.product.conversion', string='Standar Konversi', 
                                    readonly=True, 
                                    domain="[('product_id', '=', product_id)]")
    
    # Faktor ini sekarang Dinamis (Dihitung dari Qty Ceisa / Qty Invoice)
    conversion_value = fields.Float('Faktor Konversi', default=1.0, digits=(12, 6), required=True)

    evidence_file = fields.Binary('Bukti Konversi', attachment=True)
    evidence_name = fields.Char('Nama File')

    # =========================================================
    # ZONA 3: DATA CEISA (TARGET INPUT USER)
    # =========================================================
    # [UPDATE] Hapus compute='...' agar bisa diedit manual (Two-Way Calculation)
    qty_ceisa = fields.Float('Qty Ceisa (Lapor)', required=True, default=0.0,
                             store=True, readonly=False,
                             help="Isi manual angka ini sesuai BL/Packing List, sistem akan menghitung rumusnya.")
    
    uom_ceisa_id = fields.Many2one('import.reference', string='Satuan Ceisa', 
                                   domain=[('category', '=', 'uom')])

    netto = fields.Float('Netto (Kg)', required=True, default=0.0)
    bruto = fields.Float('Bruto (Kg)', default=0.0)
    volume = fields.Float('Volume (m3)', default=0.0)

    # =========================================================
    # KELOMPOK 4: VALIDASI KUOTA
    # =========================================================
    quota_detail_id = fields.Many2one('import.quota.detail', string='Gunakan Kuota (HS)', readonly=True)
    quota_header_name = fields.Char(related='quota_detail_id.quota_id.name', string='No SK (PI)', readonly=True)
    quota_sisa = fields.Float(related='quota_detail_id.remaining_quota', string='Sisa Saldo', readonly=True)
    
    quota_status = fields.Selection([
        ('ok', 'Aman'),
        ('warning', 'Hampir Habis'),
        ('over', 'Tidak Cukup'),
        ('skip', 'Non-Lartas')
    ], string='Status', compute='_compute_quota_status', store=True)

    parent_state = fields.Selection(related='request_id.state', string='Status VO', store=True)
    ls_line_ids = fields.One2many('import.request.ls.line', 'request_line_id', string='Related LS Lines')
    ls_names = fields.Char(string='No. LS', compute='_compute_ls_info', store=True)
    qty_realized_accumulated = fields.Float(string='Qty Realization', compute='_compute_ls_info',store=True)

    # =========================================================
    # LOGIC: SMART CALCULATOR (ROBUST)
    # =========================================================

    @api.onchange('product_id')
    def _onchange_product_smart(self):
        """Saat pilih produk, tarik data history + saran konversi awal"""
        if self.product_id:
            self.hs_code = self.product_id.hs_code
            self.description = self.product_id.name
            self.brand = self.product_id.brand
            self.uom_invoice_id = self.product_id.uom_id
            self.quota_detail_id = False # Reset kuota

            # 1. Cek Master Konversi Dulu
            master = self.env['import.product.conversion'].search([
                ('product_id', '=', self.product_id.id)
            ], limit=1)

            if master:
                self.conversion_id = master.id
                self.conversion_value = master.factor
                self.uom_ceisa_id = master.uom_ceisa_id
            else:
                # 2. Jika tidak ada master, cek History Transaksi Terakhir (Learning from History)
                last_used = self.env['import.request.line'].search([
                    ('product_id', '=', self.product_id.id),
                    ('uom_ceisa_id', '!=', False)
                ], order='id desc', limit=1)

                if last_used:
                    self.conversion_value = last_used.conversion_value
                    self.uom_ceisa_id = last_used.uom_ceisa_id
                else:
                    # Default
                    self.conversion_value = 1.0
                    self.uom_ceisa_id = False

    # A. LOGIC MAJU: Jika User ubah Invoice -> Update Ceisa
    @api.onchange('qty_invoice', 'conversion_value')
    def _onchange_forward_calc(self):
        if self.qty_invoice and self.conversion_value:
            # Kita set Ceisa berdasarkan rumus
            self.qty_ceisa = self.qty_invoice * self.conversion_value
            
            # Update Netto sekalian jika KG
            if self.uom_ceisa_id.code in ['KGM', 'KG']:
                self.netto = self.qty_ceisa

    # B. LOGIC MUNDUR (REVERSE): Jika User ubah Ceisa -> Update Faktor (ENGINE UTAMA)
    @api.onchange('qty_ceisa')
    def _onchange_reverse_calc(self):
        if self.qty_invoice > 0 and self.qty_ceisa > 0:
            # 1. Hitung Rumus Baru
            new_factor = self.qty_ceisa / self.qty_invoice
            self.conversion_value = new_factor

            # 2. Anomaly Detection (Peringatan Jika Faktor Aneh)
            # Cek apakah faktor baru ini melenceng jauh (>20%) dari Master/History?
            if self.conversion_id:
                old_factor = self.conversion_id.factor
                if old_factor > 0:
                    diff = abs(new_factor - old_factor) / old_factor
                    if diff > 0.2: # Limit 20%
                        return {
                            'warning': {
                                'title': 'Perbedaan Signifikan!',
                                'message': f"Faktor konversi baru ({new_factor:.4f}) berbeda {diff*100:.1f}% "
                                           f"dibanding standar sebelumnya ({old_factor:.4f}).\n"
                                           "Mohon pastikan input Qty Ceisa dan Invoice sudah benar."
                            }
                        }

    # =========================================================
    # LOGIC: SAFETY CHECK (UOM MISMATCH) [BARU]
    # =========================================================
    @api.onchange('quota_detail_id', 'uom_ceisa_id')
    def _onchange_check_uom_match(self):
        """
        Pencegahan: Cek apakah satuan barang (Ceisa) sama dengan satuan resmi Kuota.
        Jika beda, kasih warning agar user tidak salah potong saldo.
        """
        if self.quota_detail_id and self.uom_ceisa_id:
            # Ambil satuan resmi dari detail HS
            quota_uom = self.quota_detail_id.uom_id
            
            if quota_uom and self.uom_ceisa_id != quota_uom:
                return {
                    'warning': {
                        'title': 'Perbedaan Satuan!',
                        'message': f"PERHATIAN: Satuan Lapor ({self.uom_ceisa_id.name}) berbeda dengan "
                                   f"Satuan Resmi Kuota ({quota_uom.name}).\n\n"
                                   f"Pastikan angka Qty Ceisa yang Anda input ({self.qty_ceisa}) "
                                   f"sudah setara dengan satuan {quota_uom.name} agar pemotongan saldo akurat."
                    }
                }

    # =========================================================
    # LOGIC: SELF-LEARNING (AUTO-SAVE MASTER)
    # =========================================================
    
    def _update_conversion_master(self):
        """Function 'Pintar' untuk update/create master konversi otomatis"""
        for rec in self:
            # Syarat: Data harus lengkap & valid
            if rec.product_id and rec.uom_invoice_id and rec.uom_ceisa_id and rec.conversion_value > 0:
                
                # Cari Master Existing
                master = self.env['import.product.conversion'].search([
                    ('product_id', '=', rec.product_id.id),
                    ('uom_ceisa_id', '=', rec.uom_ceisa_id.id) # Harus match uom ceisa-nya juga
                ], limit=1)

                if master:
                    # UPDATE: Kita update faktornya agar sesuai realita terbaru (Self-Correcting)
                    # Tapi hanya update jika beda signifikan agar tidak spam write
                    if abs(master.factor - rec.conversion_value) > 0.0001:
                        master.write({'factor': rec.conversion_value})
                else:
                    # CREATE: Belum ada rumus? Buat baru!
                    self.env['import.product.conversion'].create({
                        'product_id': rec.product_id.id,
                        'uom_invoice_id': rec.uom_invoice_id.id,
                        'uom_ceisa_id': rec.uom_ceisa_id.id,
                        'factor': rec.conversion_value,
                        # [FIX] Menggunakan 'note' karena 'description' tidak ada di model master
                        'note': f"Auto-generated from VO {rec.request_id.name}"
                    })

    @api.model_create_multi
    def create(self, vals_list):
        records = super(ImportRequestLine, self).create(vals_list)
        # Trigger Self-Learning
        records._update_conversion_master()
        return records

    def write(self, vals):
        res = super(ImportRequestLine, self).write(vals)
        # Trigger Self-Learning jika ada perubahan angka penting
        if any(f in vals for f in ['qty_invoice', 'qty_ceisa', 'uom_ceisa_id', 'product_id']):
            self._update_conversion_master()
        return res

    # =========================================================
    # LOGIC LAINNYA (QUOTA & LS)
    # =========================================================

    @api.depends('ls_line_ids.qty_realization', 'ls_line_ids.ls_id.state', 'ls_line_ids.ls_id.name')
    def _compute_ls_info(self):
        for rec in self:
            valid_lines = rec.ls_line_ids.filtered(lambda l: l.ls_id.state != 'rejected')
            names = valid_lines.mapped('ls_id.name')
            rec.ls_names = ", ".join(unique_list(names)) if names else "-"
            rec.qty_realized_accumulated = sum(valid_lines.mapped('qty_realization'))

    @api.depends('qty_ceisa', 'quota_detail_id', 'quota_sisa')
    def _compute_quota_status(self):
        for rec in self:
            if not rec.quota_detail_id:
                rec.quota_status = 'skip'
            elif rec.qty_ceisa > rec.quota_sisa:
                rec.quota_status = 'over'
            elif rec.quota_sisa < (rec.qty_ceisa * 1.1): 
                rec.quota_status = 'warning'
            else:
                rec.quota_status = 'ok'

    def action_search_conversion(self):
        self.ensure_one()
        return {
            'name': 'Pilih Standar Konversi',
            'type': 'ir.actions.act_window',
            'res_model': 'import.product.conversion',
            'view_mode': 'tree',
            'views': [(self.env.ref('custom_import_planning.view_conversion_popup_tree').id, 'tree')],
            'target': 'new',
            'context': {'active_id': self.id, 'active_model': 'import.request.line'}
        }

    def action_search_quota(self):
        self.ensure_one() 
        domain = [('hs_code', '=', self.hs_code), ('remaining_quota', '>', 0)]
        if self.request_id.partner_id:
            domain.append(('quota_id.partner_id', '=', self.request_id.partner_id.id))
        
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
                'default_line_id': self.id
            } 
        }
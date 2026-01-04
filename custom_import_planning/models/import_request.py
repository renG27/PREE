from odoo import models, fields, api, _
from odoo.exceptions import ValidationError, UserError

class ImportRequest(models.Model):
    _name = 'import.request'
    _description = 'Import Request (VO)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc'

    name = fields.Char(string='Nomor Request', required=True, copy=False, readonly=True, index=True, default=lambda self: _('New'))
    
    # === INTEGRASI INVOICE (FITUR UTAMA) ===
    invoice_id = fields.Many2one('import.invoice', string='Pilih Invoice', 
                                 domain=[('state', '=', 'posted'), ('request_id', '=', False)],
                                 help="Pilih Invoice yang sudah POSTED dan belum digunakan di VO lain.")
    
    # === HEADER ===
    partner_id = fields.Many2one('import.partner', string='Importir', 
                                 domain=[('type', '=', 'importir')], 
                                 tracking=True)
    
    supplier_id = fields.Many2one('import.partner', string='Supplier', 
                                  domain=[('type', '=', 'supplier')], 
                                  required=True, tracking=True)
    
    valuta_id = fields.Many2one('import.reference', string='Mata Uang', 
                                domain=[('category', '=', 'valuta')],
                                required=True)

    shipment_type = fields.Selection([
        ('partial', 'Partial Shipment (Bertahap)'),
        ('full', 'Non-Partial (Sekali Kirim)')
    ], string='Tipe Pengiriman', default='partial', required=True, tracking=True,
       help="Jika Non-Partial, Anda hanya diizinkan membuat 1 dokumen LS.")

    vo_no = fields.Char(string='Nomor VO (KSO)', tracking=True)
    vo_date = fields.Date(string='Tanggal VO', tracking=True)
    
    line_ids = fields.One2many('import.request.line', 'request_id', string='Detail Barang')
    ls_ids = fields.One2many('import.request.ls', 'request_id', string='Laporan Surveyor (LS)')
    doc_ids = fields.One2many('import.request.document', 'request_id', string='Dokumen Pendukung')
    
    total_booking_qty = fields.Float(string='Total Qty', compute='_compute_total_qty', store=True)
    ls_count = fields.Integer(compute='_compute_ls_count')

    has_final_ls = fields.Boolean(compute='_compute_has_final_ls', string='Sudah Final?', store=True)

    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Diajukan (Review)'),
        ('in_progress', 'Validasi Internal'),
        ('checked', 'Siap KSO'),
        ('submission', 'Proses KSO'),
        ('approved', 'VO Terbit'),
        ('revision', 'Revisi'),
        ('rejected', 'Ditolak'),
        ('done', 'Selesai (Closed)'), 
    ], string='Status', default='draft', tracking=True)

    log_vo_ids = fields.One2many('import.request.log', 'request_id', string='Log Sejarah')

    # =========================================================
    #  AUTO-FILL DARI INVOICE (THE MAGIC ENGINE)
    # =========================================================
    
    def _prepare_lines_from_invoice(self, invoice):
        """Helper untuk standarisasi mapping data invoice ke line VO"""
        lines = []
        for inv_line in invoice.line_ids:
            lines.append((0, 0, {
                'product_id': inv_line.product_id.id,
                'hs_code': inv_line.hs_code,
                'description': inv_line.description,
                'qty_invoice': inv_line.quantity,
                'uom_invoice_id': inv_line.uom_id.id,
                'qty_ceisa': inv_line.quantity,
                'uom_ceisa_id': inv_line.uom_id.id, 
                'price_unit': inv_line.price_unit,
                'quota_detail_id': inv_line.quota_detail_id.id if inv_line.quota_detail_id else False,
            }))
        return lines

    @api.onchange('invoice_id')
    def _onchange_invoice_id(self):
        if not self.invoice_id:
            return

        inv = self.invoice_id
        # Header Sync
        self.partner_id = inv.partner_id.id
        self.supplier_id = inv.supplier_id.id
        self.valuta_id = inv.valuta_id.id
        
        # Lines Sync (Gunakan gabungan list agar cache Odoo tidak bingung)
        self.line_ids = [(5, 0, 0)] + self._prepare_lines_from_invoice(inv)

    # =========================================================
    #  KUNCI INVOICE SAAT SIMPAN (TAKEN STATUS)
    # =========================================================
    @api.model
    def create(self, vals):
        if vals.get('name', _('New')) == _('New'):
            vals['name'] = self.env['ir.sequence'].next_by_code('import.request') or _('New')
        
        # [SECURITY CHECK] Jika invoice_id ada tapi line_ids kosong (karena isu UI), isi secara paksa
        if vals.get('invoice_id') and not vals.get('line_ids'):
            invoice = self.env['import.invoice'].browse(vals['invoice_id'])
            vals['line_ids'] = self._prepare_lines_from_invoice(invoice)

        res = super(ImportRequest, self).create(vals)
        res._generate_mandatory_documents()
        
        if res.invoice_id:
            res.invoice_id.write({'request_id': res.id})
            
        return res

    def write(self, vals):
        # [LOGIC] Handle pergantian invoice
        if 'invoice_id' in vals:
            old_invoice = self.invoice_id
            new_invoice_id = vals.get('invoice_id')
            
            if old_invoice:
                old_invoice.write({'request_id': False})
            
            if new_invoice_id:
                new_inv = self.env['import.invoice'].browse(new_invoice_id)
                new_inv.write({'request_id': self.id})
                
                # [SECURITY CHECK] Pastikan lines ikut terupdate jika invoice berubah lewat Write
                if not vals.get('line_ids'):
                    vals['line_ids'] = [(5, 0, 0)] + self._prepare_lines_from_invoice(new_inv)

        return super(ImportRequest, self).write(vals)

    def unlink(self):
        for rec in self:
            if rec.invoice_id:
                rec.invoice_id.write({'request_id': False})
        return super(ImportRequest, self).unlink()

    # =========================================================
    #  AUTO-GENERATE DOKUMEN (STANDARD)
    # =========================================================
    def _generate_mandatory_documents(self):
        doc_types = self.env['import.reference'].search([
            ('category', '=', 'doc_type'),
            ('required_stage', 'in', ['submit_vo', 'confirm_vo']) 
        ])
        
        for doc_type in doc_types:
            existing = self.doc_ids.filtered(lambda d: d.type_id == doc_type)
            if not existing:
                self.env['import.request.document'].create({
                    'request_id': self.id,
                    'type_id': doc_type.id,
                    'doc_no': False,
                    'doc_date': False
                })

    def check_document_completeness(self, target_stage):
        missing_docs = []
        for doc in self.doc_ids:
            if doc.type_id.required_stage == target_stage and not doc.file_upload:
                missing_docs.append(doc.type_id.name)
        
        if missing_docs:
            raise ValidationError(f"Dokumen berikut WAJIB diupload untuk tahap ini:\n- " + "\n- ".join(missing_docs))

    # =========================================================
    #  BUTTON ACTIONS
    # =========================================================
    def action_submit(self):
        if not self.line_ids:
            raise UserError("Mohon isi detail barang terlebih dahulu.")
        self.check_document_completeness('submit_vo')
        self.state = 'submitted'
        self._log_history('submit', 'Dokumen diajukan ke Import Dept.')

    def action_start_review(self):
        self.state = 'in_progress'
        self._log_history('submit', 'Mulai validasi internal.')

    def action_validate_internal(self):
        self.check_document_completeness('confirm_vo')
        self.state = 'checked'
        self._log_history('confirm', 'Validasi Internal OK. Siap KSO.')

    def action_submit_kso(self):
        self.state = 'submission'
        self._log_history('submit', 'Dokumen dikirim ke KSO.')

    def action_approve(self):
        candidates = self.doc_ids.filtered(lambda d: d.doc_no and d.type_id.required_stage == 'confirm_vo')
        target_doc = False
        
        for doc in candidates:
            doc_name = doc.type_id.name.upper()
            if 'VO' in doc_name or 'KSO' in doc_name or 'PERSETUJUAN' in doc_name:
                target_doc = doc
                break
        
        if not target_doc and candidates:
            target_doc = candidates[0]

        if target_doc:
            self.vo_no = target_doc.doc_no
            self.vo_date = target_doc.doc_date or fields.Date.today()

        if not self.vo_no:
            raise ValidationError(
                "Gagal Approve!\n"
                "Sistem tidak menemukan 'Nomor Dokumen' pada tabel dokumen pendukung (Surat VO/KSO).\n\n"
                "Mohon isi kolom 'No. Dokumen' di baris dokumen VO terlebih dahulu."
            )
        
        self.state = 'approved'
        self.doc_ids.write({'is_locked': True})
        self._log_history('confirm', f'VO Terbit No: {self.vo_no}. Dokumen dikunci.')

    def action_reject(self):
        self.state = 'rejected'
        self._log_history('reject', 'Pengajuan VO ditolak.')

    def action_ask_revision(self):
        self.state = 'revision'
        self._log_history('reject', 'Dokumen dikembalikan untuk revisi.')

    def action_reset_draft(self):
        self.state = 'draft'
        self.doc_ids.write({'is_locked': False})
        self._log_history('reject', 'Reset manual ke draft.')

    def action_close_vo(self):
        self.ensure_one()
        last_ls = self.env['import.request.ls'].search([
            ('request_id', '=', self.id),
            ('state', '!=', 'rejected')
        ], order='id desc', limit=1)

        if last_ls:
            last_ls.write({'is_last_ls': True})
            self._log_history('close', f"VO Ditutup. LS {last_ls.name} ditetapkan sebagai LS Final.")
        else:
            self._log_history('close', "VO Ditutup tanpa realisasi LS.")

        self.state = 'done'

    def action_reopen_vo(self):
        self.ensure_one()
        last_ls = self.env['import.request.ls'].search([
            ('request_id', '=', self.id),
            ('is_last_ls', '=', True)
        ], order='id desc', limit=1)

        if last_ls:
            last_ls.write({'is_last_ls': False})
            self._log_history('reopen', f"VO Dibuka Kembali. Status Final pada LS {last_ls.name} dicabut.")
        else:
            self._log_history('reopen', "VO Dibuka Kembali.")

        self.state = 'approved'

    # =========================================================
    #  COMPUTE & HELPER
    # =========================================================
    @api.depends('line_ids.qty_ceisa')
    def _compute_total_qty(self):
        for rec in self:
            rec.total_booking_qty = sum(rec.line_ids.mapped('qty_ceisa'))

    def _compute_ls_count(self):
        for rec in self:
            rec.ls_count = len(rec.ls_ids)
            
    def action_view_invoice(self):
        self.ensure_one()
        if not self.invoice_id:
            return
        return {
            'name': 'Source Invoice',
            'type': 'ir.actions.act_window',
            'res_model': 'import.invoice',
            'view_mode': 'form',
            'res_id': self.invoice_id.id,
        }

    def action_view_ls(self):
        self.ensure_one()
        return {
            'name': 'Laporan Surveyor',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request.ls',
            'view_mode': 'tree,form',
            'domain': [('request_id', '=', self.id)],
            'context': {'default_request_id': self.id}
        }
    
    @api.depends('ls_ids.is_last_ls', 'ls_ids.state')
    def _compute_has_final_ls(self):
        for rec in self:
            rec.has_final_ls = any(ls.is_last_ls and ls.state != 'rejected' for ls in rec.ls_ids)

    def action_add_extra_ls(self):
        self.ensure_one()
        if self.state == 'done':
            raise ValidationError("VO sudah DITUTUP (Closed). Silakan Reopen VO terlebih dahulu jika ingin menambah LS.")

        if self.shipment_type == 'partial' and not self.has_final_ls:
             raise ValidationError("Tombol ini hanya aktif jika sudah ada LS yang ditandai sebagai 'LS Terakhir'.")

        if self.shipment_type == 'full':
            active_ls_count = self.env['import.request.ls'].search_count([
                ('request_id', '=', self.id),
                ('state', '!=', 'rejected') 
            ])
            if active_ls_count > 0:
                raise ValidationError("VO ini bertipe 'Non-Partial' (Sekali Kirim) dan sudah memiliki LS aktif.")

        self._log_history('confirm', 'Membuka form pembuatan LS Susulan.')

        return {
            'name': 'Buat LS Susulan',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request.ls',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_request_id': self.id,
                'default_state': 'draft',
                'default_is_extra': True, 
            }
        }
    
    def _log_history(self, action_key, note_text):
        self.env['import.request.log'].create({
            'request_id': self.id,
            'type': 'vo',
            'action': action_key,
            'note': note_text,
        })
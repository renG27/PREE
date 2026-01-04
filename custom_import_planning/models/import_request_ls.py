from odoo import models, fields, api, _
from odoo.exceptions import ValidationError, UserError
import logging
_logger = logging.getLogger(__name__)

class ImportRequestLS(models.Model):
    _name = 'import.request.ls'
    _description = 'Realisasi LS & Logistik Shipment'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    # === HEADER LS ===
    name = fields.Char('Ref Internal', default='New', copy=False, readonly=True)
    ls_number = fields.Char('Nomor LS', tracking=True)
    ls_date = fields.Date('Tanggal LS', tracking=True)
    
    request_id = fields.Many2one('import.request', string='Ref VO', required=True, ondelete='cascade')
    partner_id = fields.Many2one(related='request_id.partner_id', string='Importir', store=True)
    supplier_id = fields.Many2one(related='request_id.supplier_id', string='Supplier', store=True)
    
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('in_progress', 'In Progress'),
        ('checked', 'Checked'),
        ('submission', 'Submission Surveyor'),
        ('approved', 'LS Approved'),
        ('rejected', 'Rejected'),
        ('revision', 'Revisi'),
        ('done', 'Job Created'),
    ], string='Status LS', default='draft', tracking=True)
    is_extra = fields.Boolean('Status Susulan', default=False, readonly=True, copy=False)
    
    # [UPDATE] Logic Last LS
    is_last_ls = fields.Boolean('Ini LS Terakhir?', default=False, 
                                help="Jika dicentang & Approved, sisa saldo VO akan ditutup.")

    # === PIHAK EKSEKUSI ===
    ppjk_id = fields.Many2one('import.partner', string='PPJK', domain=[('type','=','ppjk')])
    plb_owner_id = fields.Many2one('import.partner', string='Pengusaha PLB', domain=[('type','=','plb')])
    owner_id = fields.Many2one('import.partner', string='Pemilik Barang', domain=[('type','=','importir')])
    office_id = fields.Many2one('import.office', string='KPPBC Pengawas')
    
    doc_type = fields.Selection([
        ('20', 'BC 2.0 - Impor Umum'),
        ('16', 'BC 1.6 - Masuk PLB'),
        ('28', 'BC 2.8 - Keluar PLB Lokal'),
        ('33', 'BC 3.3 - Keluar PLB Ekspor'),
        ('331', 'P3BET - Konsolidasi')
    ], string='Tipe Dokumen BC', default='28')

    # === LOGISTIK (PER SHIPMENT) ===
    loading_port_id = fields.Many2one('import.port', string='Pelabuhan Muat')
    discharge_port_id = fields.Many2one('import.port', string='Pelabuhan Bongkar')
    transport_mode_id = fields.Many2one('import.reference', string='Cara Angkut', domain=[('category','=','transport')])
    vessel_name = fields.Char('Nama Sarana (Kapal/Flight)')
    voyage_no = fields.Char('No. Voyage / Flight')
    arrival_date_eta = fields.Date('Perkiraan Tiba (ETA)')

    # === KEUANGAN (PER SHIPMENT) ===
    valuta_id = fields.Many2one(related='request_id.valuta_id', string='Mata Uang', readonly=True)
    ndpbm = fields.Float('NDPBM (Kurs Pajak)', digits=(12, 4), default=1.0)
    
    cif = fields.Float('Total CIF (Shipment)', help="Nilai Invoice untuk shipment ini")
    freight = fields.Float('Freight')
    insurance = fields.Float('Asuransi')

    # === DATA FISIK (PER SHIPMENT) ===

    total_netto = fields.Float('Total Netto (Kg)', compute='_compute_totals', store=True)
    total_bruto = fields.Float('Total Bruto (Kg)', compute='_compute_totals', store=True)
    total_volume = fields.Float('Total Volume (m3)', compute='_compute_totals', store=True)
    # === RELASI DETIL ===
    line_ids = fields.One2many('import.request.ls.line', 'ls_id', string='Barang Shipment')
    container_ids = fields.One2many('import.request.container', 'ls_id', string='Kontainer')
    
    # Dokumen di LS menggunakan model yang sama (import.request.document) 
    # tapi terhubung lewat field ls_id
    ceisa_doc_ids = fields.One2many('import.request.document', 'ls_id', string='Dokumen Pelengkap')
    job_count = fields.Integer(compute='_compute_job_count', string='Job Count')

    def _compute_job_count(self):
        for rec in self:
            # Hitung Job Order yang me-refer ke LS ini
            rec.job_count = self.env['import.job'].search_count([('ls_id', '=', rec.id)])

    # 2. Action Smart Button (Klik Tombol 'Job Order')
    def action_view_job(self):
        self.ensure_one()
        return {
            'name': 'Job Orders',
            'type': 'ir.actions.act_window',
            'res_model': 'import.job',
            'view_mode': 'tree,form',
            'domain': [('ls_id', '=', self.id)],
            'context': {'default_ls_id': self.id}, # Agar kalau create baru, otomatis link
        }
    
    @api.depends('line_ids.netto', 'line_ids.bruto', 'line_ids.volume')
    def _compute_totals(self):
        for rec in self:
            rec.total_netto = sum(rec.line_ids.mapped('netto'))
            rec.total_bruto = sum(rec.line_ids.mapped('bruto'))
            rec.total_volume = sum(rec.line_ids.mapped('volume'))
            
    # =========================================================
    #  AUTO-FILL FORM SAAT DIBUKA (DEFAULT GET)
    # =========================================================
    @api.model
    def default_get(self, fields_list):
        res = super(ImportRequestLS, self).default_get(fields_list)
        
        request_id = self.env.context.get('default_request_id')
        
        if request_id:
            vo = self.env['import.request'].browse(request_id)
            
            # [LOGIC] Jika Non-Partial, paksa Last LS = True
            if vo.shipment_type == 'full':
                res['is_last_ls'] = True

            # 1. SIAPKAN DOKUMEN (GABUNGAN DARI VO + TEMPLATE BARU)
            doc_lines = []
            existing_type_ids = [] 
            
            # A. Copy Dokumen yang SUDAH ADA di VO
            for doc in vo.doc_ids:
                if doc.file_upload: 
                    doc_lines.append((0, 0, {
                        'type_id': doc.type_id.id,
                        'doc_no': doc.doc_no,
                        'doc_date': doc.doc_date,
                        'file_upload': doc.file_upload,
                        'file_name': doc.file_name,
                        'send_to_pib': True 
                    }))
                    existing_type_ids.append(doc.type_id.id)
            
            # B. Tambahkan Template Dokumen Wajib untuk LS
            ls_template_docs = self.env['import.reference'].search([
                ('category', '=', 'doc_type'),
                ('required_stage', 'in', ['submit_ls', 'confirm_ls']) 
            ])
            
            for ldoc in ls_template_docs:
                if ldoc.id not in existing_type_ids:
                    doc_lines.append((0, 0, {
                        'type_id': ldoc.id,
                        'send_to_pib': ldoc.is_pib_default 
                    }))

            if 'ceisa_doc_ids' in fields_list:
                res['ceisa_doc_ids'] = doc_lines

            # 2. SIAPKAN BARANG (HITUNG SISA SALDO)
            lines = []
            for line in vo.line_ids:
                previous_ls_lines = self.env['import.request.ls.line'].search([
                    ('request_line_id', '=', line.id),
                    ('ls_id.state', '!=', 'rejected') 
                ])
                total_used_ceisa = sum(previous_ls_lines.mapped('qty_realization'))
                
                remaining_ceisa = line.qty_ceisa - total_used_ceisa
                
                remaining_invoice = 0
                if line.conversion_value:
                    remaining_invoice = remaining_ceisa / line.conversion_value
                
                if remaining_ceisa > 0.001:
                    lines.append((0, 0, {
                        'request_line_id': line.id,
                        'qty_realization': remaining_ceisa, 
                        'qty_invoice': remaining_invoice,
                        'netto': remaining_ceisa if line.uom_ceisa_id.code in ['KGM', 'KG'] else 0
                    }))
            
            if 'line_ids' in fields_list:
                res['line_ids'] = lines
                
        return res

    # =========================================================
    #  HELPER: GENERATE DOKUMEN WAJIB (JIKA BELUM ADA)
    # =========================================================
    def _generate_mandatory_documents(self):
        """
        Menarik dokumen wajib (submit_ls & confirm_ls).
        """
        doc_types = self.env['import.reference'].search([
            ('category', '=', 'doc_type'),
            ('required_stage', 'in', ['submit_ls', 'confirm_ls']) 
        ])
        
        for doc_type in doc_types:
            existing = self.ceisa_doc_ids.filtered(lambda d: d.type_id == doc_type)
            if not existing:
                self.env['import.request.document'].create({
                    'ls_id': self.id,
                    'type_id': doc_type.id,
                    'send_to_pib': doc_type.is_pib_default
                })

    # =========================================================
    #  METHOD CREATE (GABUNGAN NUMBERING + GENERATE DOC)
    # =========================================================
    @api.model
    def create(self, vals):
        request_id = vals.get('request_id') or self.env.context.get('default_request_id')
        
        # [LOGIC] Validasi Ganda (Double Lock)
        # Cegah user bypass validasi tombol dengan cara import data
        if request_id:
            vo = self.env['import.request'].browse(request_id)
            if vo.shipment_type == 'full':
                active_ls_count = self.search_count([
                    ('request_id', '=', request_id),
                    ('state', '!=', 'rejected')
                ])
                if active_ls_count > 0:
                    raise ValidationError(f"VO {vo.name} bertipe 'Non-Partial'. Tidak boleh ada lebih dari 1 LS aktif.")
                
                # Paksa jadi Last LS jika Non-Partial
                vals['is_last_ls'] = True

        # 1. LOGIC NUMBERING (MAX + 1)
        if vals.get('name', 'New') == 'New':
            
            if request_id:
                vo = self.env['import.request'].browse(request_id)
                
                # Cari nomor terbesar yg masih aktif di DB
                last_ls = self.search([
                    ('request_id', '=', request_id),
                    ('name', 'like', f"{vo.name}-%") 
                ], order='name desc', limit=1)
                
                if last_ls:
                    try:
                        last_number = int(last_ls.name.split('-')[-1])
                        seq_number = last_number + 1
                    except ValueError:
                        seq_number = 1
                else:
                    seq_number = 1
                
                vals['name'] = f"{vo.name}-{seq_number:02d}"
            
            else:
                # Fallback Safety
                vals['name'] = self.env['ir.sequence'].next_by_code('import.request.ls') or 'New'

        # 2. BUAT RECORD
        res = super(ImportRequestLS, self).create(vals)
        
        # 3. GENERATE DOKUMEN (POST-CREATE)
        # Panggil helper untuk memastikan dokumen wajib muncul
        res._generate_mandatory_documents()
        
        return res
    
    # === 2. VALIDASI KELENGKAPAN DOKUMEN ===
    def check_document_completeness(self, target_stage):
        """
        Validasi upload file wajib.
        target_stage: 'submit_ls' atau 'confirm_ls'
        """
        missing_docs = []
        for doc in self.ceisa_doc_ids:
            # Jika dokumen ini wajib untuk stage target, tapi file kosong -> Error
            if doc.type_id.required_stage == target_stage and not doc.file_upload:
                missing_docs.append(doc.type_id.name)
        
        if missing_docs:
            raise ValidationError(f"Dokumen berikut WAJIB diupload untuk tahap ini:\n- " + "\n- ".join(missing_docs))
    
    
    # === WORKFLOW BUTTONS ===
    def action_submit(self):
        if not self.line_ids:
            raise ValidationError("Mohon isi detail barang terlebih dahulu.")
            
        # [CHECK] Dokumen wajib Submit LS
        self.check_document_completeness('submit_ls')
        
        self.state = 'submitted'
    
    def action_start_review(self):
        self.state = 'in_progress'

    def action_ask_revision(self):
        self.state = 'revision'

    def action_validate_internal(self):
        self.state = 'checked'

    def action_submit_surveyor(self):
        self.state = 'submission'

    def action_approve(self):
        """
        Finalisasi LS. 
        1. Cek dokumen wajib confirm_ls.
        2. Ambil No LS dari dokumen ke Header.
        3. [NEW] Generate dokumen untuk syarat Job Order (PIB).
        """
        # A. Cek Kelengkapan
        self.check_document_completeness('confirm_ls')

        # B. Auto Fill No LS & Tanggal dari Dokumen
        candidates = self.ceisa_doc_ids.filtered(lambda d: d.doc_no and d.type_id.required_stage == 'confirm_ls')
        target_doc = False
        
        # Cari yang namanya mengandung 'LS' atau 'SURVEYOR'
        for doc in candidates:
            doc_name = doc.type_id.name.upper()
            if 'LS' in doc_name or 'SURVEYOR' in doc_name or 'LAPORAN' in doc_name:
                target_doc = doc
                break
        
        if not target_doc and candidates:
            target_doc = candidates[0]

        if target_doc:
            self.ls_number = target_doc.doc_no
            self.ls_date = target_doc.doc_date or fields.Date.today()

        # C. Validasi Header (Wajib Terisi)
        if not self.ls_number:
             raise ValidationError(
                "Gagal Approve!\n"
                "Sistem tidak menemukan 'Nomor LS' pada tabel dokumen pendukung.\n"
                "Mohon isi kolom 'No. Dokumen' pada baris Laporan Surveyor."
            )
        
        # D. Set Status
        self.state = 'approved'

        # E. [NEW] GENERATE DOKUMEN SYARAT PIB (Job Order)
        # Ambil dokumen yg required_stage = 'generate_job'
        job_docs = self.env['import.reference'].search([
            ('category', '=', 'doc_type'),
            ('required_stage', '=', 'generate_job')
        ])
        
        existing_ids = self.ceisa_doc_ids.mapped('type_id.id')
        
        for jdoc in job_docs:
            if jdoc.id not in existing_ids:
                self.env['import.request.document'].create({
                    'ls_id': self.id,
                    'type_id': jdoc.id,
                    'doc_no': False,
                    'doc_date': False,
                    'send_to_pib': jdoc.is_pib_default 
                })
        
    def action_reject(self):
        self.state = 'rejected'

    def action_update_kurs(self):
        self.ensure_one()
        if not self.valuta_id:
            raise UserError("Harap pilih Mata Uang di Header VO terlebih dahulu.")

        if self.valuta_id.code == 'IDR':
            self.ndpbm = 1.0
            return

        target_date = fields.Date.context_today(self)
        rate_line = self.env['import.kurs.kemenkeu.line'].search([
            ('valuta_id', '=', self.valuta_id.id),
            ('state', '=', 'confirmed'),
            ('start_date', '<=', target_date),
            ('end_date', '>=', target_date)
        ], limit=1, order='id desc')

        if rate_line:
            self.ndpbm = rate_line.rate
        else:
            raise UserError(f"Data Kurs Pajak tidak ditemukan untuk tanggal {target_date}.")

    # === GENERATE JOB (Per Shipment) ===
    # ACTION: GENERATE JOB ORDER (MULTI-LINE LOOP)
    # =========================================================
    def action_generate_job(self):
        self.ensure_one()
        
        # 1. Validasi Dokumen
        self.check_document_completeness('generate_job')

        # 2. Validasi Data Header
        errors = []
        total_netto_ls = sum(self.line_ids.mapped('netto'))
        if total_netto_ls <= 0: 
            errors.append("- Total Netto (Kg) belum terisi (cek detil barang)")
        if not self.office_id: 
            errors.append("- KPPBC Pengawas wajib dipilih")
            
        if errors:
            raise ValidationError("DATA BELUM LENGKAP!\nLengkapi Tab 'Data Ceisa / Logistik':\n" + "\n".join(errors))

        # 3. Create Header Job
        job_vals = {
            'state': 'draft',
            
            # Link Balik ke LS
            'ls_id': self.id, 
            
            # Ambil data Pihak dari LS
            'importir_id': self.partner_id.id, 
            'supplier_id': self.supplier_id.id,
            'ppjk_id': self.ppjk_id.id,
            'plb_owner_id': self.plb_owner_id.id, 
            'owner_id': self.owner_id.id,         
            
            # Dokumen & Logistik
            'doc_type': self.doc_type, 
            'office_id': self.office_id.id,
            'loading_port_id': self.loading_port_id.id,
            'discharge_port_id': self.discharge_port_id.id,
            'transport_mode_id': self.transport_mode_id.id,
            'vessel_name': self.vessel_name,
            'voyage_no': self.voyage_no,
            'arrival_date_eta': self.arrival_date_eta,
            
            # Keuangan
            'valuta_id': self.valuta_id.id,
            'ndpbm': self.ndpbm,
            'cif': self.cif,
            'freight': self.freight,
            'insurance': self.insurance,
            'bruto_total': self.total_bruto,
            'netto_total': total_netto_ls,
        }
        
        new_job = self.env['import.job'].create(job_vals)
        
        # 4. LOOPING BARANG (TRANSFER DARI LS LINE -> JOB LINE)
        for line in self.line_ids:
            self.env['import.job.line'].create({
                'job_id': new_job.id,
                'product_id': line.product_id.id,
                'description': line.description,
                'hs_code': line.hs_code,
                'brand': line.brand,
                # 'origin_country_id': line.origin_country_id.id, # Uncomment jika field ini ada
                
                'conversion_id': line.conversion_id.id,
                # Mapping Qty
                'qty': line.qty_realization,     # Utama (Stok/Ceisa)
                'uom_id': line.uom_id.id, 
                
                'qty_invoice': line.qty_invoice, # Info Invoice
                'uom_invoice_id': line.uom_invoice_id.id,
                'price_unit' : line.price_unit.id,
                # Fisik & Dimensi
                'netto': line.netto,
                'bruto': line.bruto,
                'volume': line.volume,

                # [NEW] KEMASAN (Packaging)
                # Pastikan field 'packaging_qty' dan 'packaging_id' ada di LS Line dan Job Line
                'packaging_qty': line.package_qty, 
                'packaging_id': line.package_id.id,
            })
        
        # 5. Container
        for cont in self.container_ids:
            self.env['import.job.container'].create({
                'job_id': new_job.id,
                'container_no': cont.container_no,
                'seal_no': cont.seal_no,
                'size_id': cont.size_id.id,
                'type_id': cont.type_id.id,
            })
            
        # 6. Dokumen
        for doc in self.ceisa_doc_ids.filtered(lambda x: x.send_to_pib and x.file_upload):
            self.env['import.job.document'].create({
                'job_id': new_job.id,
                'type_id': doc.type_id.id,
                'doc_no': doc.doc_no,
                'doc_date': doc.doc_date,
                'file_upload': doc.file_upload,
                'file_name': doc.file_name,
            })

        self.write({'state': 'done'})
        self.message_post(body=f"Job Order Created: <a href='#' data-oe-model='import.job' data-oe-id='{new_job.id}'>{new_job.name}</a>")
        
        return {
            'name': 'Job Order (PIB)',
            'type': 'ir.actions.act_window',
            'res_model': 'import.job',
            'view_mode': 'form',
            'res_id': new_job.id,
            'target': 'current',
        }


class ImportRequestLSLine(models.Model):
    _name = 'import.request.ls.line'
    _description = 'Detail Barang LS'

    ls_id = fields.Many2one('import.request.ls', string='LS Ref', required=True, ondelete='cascade')
    request_line_id = fields.Many2one('import.request.line', string='Ref Barang VO', required=True)
    
    # === IDENTITAS ===
    product_id = fields.Many2one(related='request_line_id.product_id', store=True)
    hs_code = fields.Char(related='request_line_id.hs_code', string='HS Code', readonly=True)
    description = fields.Char(related='request_line_id.description', string='Uraian', readonly=True)
    brand = fields.Char(related='request_line_id.brand', string='Merk', readonly=True)
    origin_country_id = fields.Many2one(related='request_line_id.origin_country_id', string='Negara Asal', readonly=True)

    conversion_id = fields.Many2one(related='request_line_id.conversion_id', string='Standar Konversi', store=True, readonly=True)
    # === FAKTOR (Tetap Readonly sebagai acuan) ===
    conversion_value = fields.Float(related='request_line_id.conversion_value', string='Faktor', readonly=True)
    
    # === INPUT FLEKSIBEL (Bisa Edit Keduanya) ===
    # Hapus compute, jadikan field biasa agar bisa diedit manual
    qty_invoice = fields.Float('Qty Inv (Parsial)', required=True, default=0.0)
    uom_invoice_id = fields.Many2one(related='request_line_id.uom_invoice_id', string='Sat. Inv', readonly=True)
    price_unit = fields.Float('Harga Satuan')
    qty_realization = fields.Float('Qty Ceisa (LS)', required=True, default=0.0)
    uom_id = fields.Many2one(related='request_line_id.uom_ceisa_id', string='Sat. Ceisa', readonly=True)

    # === FISIK ===
    netto = fields.Float('Netto (Kg)', default=0.0)
    bruto = fields.Float('Bruto (Kg)', default=0.0)
    volume = fields.Float('Volume (m3)', default=0.0)

    package_qty = fields.Integer('Jml Kemasan')
    package_id = fields.Many2one('import.reference', string='Jenis Kemasan', domain=[('category','=','packaging')])

    

    # === LOGIC ONCHANGE (BANTU HITUNG) ===
    @api.onchange('qty_invoice')
    def _onchange_qty_invoice(self):
        """
        Kalau user isi Qty Invoice, sistem bantu hitung Qty Ceisa.
        Tapi user TETAP BISA edit Qty Ceisa manual setelahnya.
        """
        if self.qty_invoice and self.conversion_value:
            self.qty_realization = self.qty_invoice * self.conversion_value
            # Auto update netto juga jika KG
            if self.uom_id.code in ['KGM', 'KG']:
                self.netto = self.qty_realization

    @api.onchange('qty_realization')
    def _onchange_qty_realization(self):
        """
        Kalau user isi Qty Ceisa (Netto), update Netto fisik juga.
        Kita TIDAK update balik Qty Invoice, karena biasanya Qty Invoice itu angka bulat/pasti dari supplier.
        """
        if self.uom_id.code in ['KGM', 'KG']:
            self.netto = self.qty_realization

class ImportRequestContainer(models.Model):
    _name = 'import.request.container'
    _description = 'Detail Kontainer LS'
    
    ls_id = fields.Many2one('import.request.ls', string='LS Ref', ondelete='cascade')
    
    container_no = fields.Char('Nomor Kontainer', required=True)
    seal_no = fields.Char('Nomor Seal')
    
    size_id = fields.Many2one('import.reference', string='Ukuran', domain=[('category','=','container')])
    type_id = fields.Many2one('import.reference', string='Tipe', domain=[('category','=','container')])
    
    display_name = fields.Char(compute='_compute_display_name')
    
    @api.depends('container_no', 'size_id')
    def _compute_display_name(self):
        for rec in self:
            size = rec.size_id.name if rec.size_id else ''
            rec.display_name = f"{rec.container_no} ({size})" if size else rec.container_no
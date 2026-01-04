from odoo import models, fields, api

class ImportReference(models.Model):
    _inherit = 'import.reference'
    
    # === [YANG KURANG TADI] ===
    # Tanpa field ini, Odoo crash saat Create Request VO
    is_mandatory = fields.Boolean('Wajib Ada?', default=False, 
                                  help="Jika dicentang, dokumen ini wajib diupload saat Request VO.")
    
    # === Field Lainnya (Sudah Benar) ===
    required_stage = fields.Selection([
        ('submit_vo', 'Saat Request VO'),
        ('confirm_vo', 'Saat Confirm VO'),
        ('submit_ls', 'Saat Request LS'),
        ('confirm_ls', 'Saat Confirm LS'),
        ('generate_job', 'Saat Generate Job (Handover)'),
    ], string='Wajib Lengkap Saat?', help="Pilih tahap dimana dokumen ini WAJIB ada (File + No + Tanggal).")

    default_note = fields.Char('Default Note Tahapan', 
                               help="Pesan instruksi otomatis (Misal: 'Wajib untuk VO')")
    
    is_pib_default = fields.Boolean('Default Transfer ke PIB', 
        help="Jika dicentang, dokumen tipe ini akan otomatis terpilih untuk dikirim ke Job Order.")

    @api.onchange('required_stage')
    def _onchange_required_stage(self):
        if not self.required_stage:
            return
        
        stage_notes = {
            'submit_vo': 'Syarat untuk Pengajuan VO',
            'confirm_vo': 'Syarat untuk Menyelesaikan VO',
            'submit_ls': 'Syarat untuk Pengajuan LS',
            'confirm_ls': 'Syarat untuk Menyelesaikan LS',
            'generate_job': 'Syarat untuk Pengajuan PIB'
        }
        self.default_note = stage_notes.get(self.required_stage, '')
        
# INHERIT CUSTOM PARTNER (Bukan res.partner)
class ImportPartner(models.Model):
    _inherit = 'import.partner'

    quota_count = fields.Integer(compute='_compute_quota_count', string='Jumlah PI')

    def _compute_quota_count(self):
        for partner in self:
            partner.quota_count = self.env['import.quota'].search_count([('partner_id', '=', partner.id)])

    def action_view_quotas(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Persetujuan Impor',
            'res_model': 'import.quota',
            'view_mode': 'tree,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }

# INHERIT CUSTOM PRODUCT (Bukan product.product)
class ImportProduct(models.Model):
    _inherit = 'import.product'
    
    quota_info = fields.Char(compute='_compute_quota_info', string='Info PI')
    
    def _compute_quota_info(self):
        for product in self:
            # 1. Validasi: Jika HS Code kosong, tidak bisa cari PI
            if not product.hs_code:
                product.quota_info = "HS Code Kosong"
                continue

            # 2. Cari Detail Kuota berdasarkan HS CODE
            #    Hanya ambil yang punya sisa saldo > 0
            candidate_details = self.env['import.quota.detail'].search([
                ('hs_code', '=', product.hs_code),
                ('remaining_quota', '>', 0),
                # Pastikan Headernya juga Aktif (Tanggal masuk, file ada)
                ('quota_id.is_active_quota', '=', True)
            ])

            # 3. Filter Pengecualian (Exclude)
            #    Cek ke Header PI masing-masing detail
            valid_details = self.env['import.quota.detail']
            
            for detail in candidate_details:
                header = detail.quota_id
                is_excluded = False
                
                # Cek tabel child (product_ids) di Header PI
                # Apakah produk INI secara spesifik dilarang di PI tersebut?
                # (Optimasi: search count lebih cepat daripada loop recordset python)
                excluded_count = self.env['import.quota.product'].search_count([
                    ('quota_id', '=', header.id),
                    ('product_id', '=', product.id),
                    ('is_excluded', '=', True)
                ])
                
                if excluded_count > 0:
                    is_excluded = True
                
                # Jika tidak di-exclude, masukkan ke daftar valid
                if not is_excluded:
                    valid_details += detail

            # 4. Hitung Total & Format String
            if valid_details:
                total_sisa = sum(valid_details.mapped('remaining_quota'))
                # Format {:,.0f} agar ada pemisah ribuan (Contoh: 50,000)
                product.quota_info = f"{len(valid_details)} PI (HS Match). Total Sisa: {total_sisa:,.0f}"
            else:
                product.quota_info = "Tidak ada PI (HS Match)"
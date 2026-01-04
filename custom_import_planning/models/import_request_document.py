from odoo import models, fields, api
from odoo.exceptions import UserError

class ImportRequestDocument(models.Model):
    _name = 'import.request.document'
    _description = 'Dokumen Pendukung Planning'
    _rec_name = 'type_id' # Biar kalau dipanggil muncul nama tipenya

    # Link ke VO (Header Utama)
    request_id = fields.Many2one('import.request', string='Request Ref (VO)', ondelete='cascade')
    
    # [NEW] Link ke LS (Shipment/Logistik) - INI YANG HILANG SEBELUMNYA
    ls_id = fields.Many2one('import.request.ls', string='LS Ref', ondelete='cascade')
    
    type_id = fields.Many2one('import.reference', string='Tipe Dokumen', 
                              domain=[('category', '=', 'doc_type')], required=True)
    
    doc_no = fields.Char('Nomor Dokumen')
    doc_date = fields.Date('Tanggal Dokumen')
    file_upload = fields.Binary('File (PDF)', attachment=True)
    file_name = fields.Char('File Name')
    
    # Tambah store=True biar performa lebih cepat saat load list banyak
    stage_note = fields.Char(related='type_id.default_note', string='Tahapan Wajib', readonly=True, store=True)

    # === TRACKING AUDIT ===
    create_uid = fields.Many2one('res.users', 'Uploaded By', readonly=True)
    create_date = fields.Datetime('Uploaded On', readonly=True)

    is_locked = fields.Boolean('Locked', default=False, copy=False)

    # FIELD CHECKLIST
    send_to_pib = fields.Boolean('Transfer ke PIB?', default=False, 
                                 help="Centang jika dokumen ini ingin dibawa ke Job Order")

    @api.onchange('type_id')
    def _onchange_type_id_pib(self):
        if self.type_id:
            self.send_to_pib = self.type_id.is_pib_default
        else:
            self.send_to_pib = False
        
    def action_toggle_lock(self):
        """Fitur untuk mengunci dokumen agar tidak bisa diedit/hapus sembarangan"""
        for rec in self:
            rec.is_locked = not rec.is_locked
    
    @api.ondelete(at_uninstall=False)
    def _unlink_except_locked(self):
        for rec in self:
            if rec.is_locked:
                raise UserError(
                    f"⛔ AKSES DITOLAK!\n\n"
                    f"Dokumen '{rec.type_id.name}' sedang TERKUNCI.\n"
                    f"Silakan klik ikon Gembok Merah untuk membuka kunci terlebih dahulu."
                )
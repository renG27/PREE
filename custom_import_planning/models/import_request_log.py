from odoo import models, fields, api

class ImportRequestLog(models.Model):
    _name = 'import.request.log'
    _description = 'Log History Proses VO/LS'
    _order = 'create_date desc'

    request_id = fields.Many2one('import.request', string='Request Ref', ondelete='cascade')
    
    # Jenis Log (Masuk ke Tab VO atau Tab LS?)
    type = fields.Selection([
        ('vo', 'Proses VO'),
        ('ls', 'Proses LS')
    ], string='Tipe Log', required=True)
    
    # Siapa dan Kapan (Otomatis oleh Odoo via create_uid & create_date)
    # Kita tampilkan saja lewat XML
    
    # Status Aksi
    action = fields.Selection([
        ('submit', 'Submit / Request'),
        ('confirm', 'Confirm / Terbit'),
        ('reject', 'Reject / Revisi'),
        ('print', 'Cetak Dokumen')
    ], string='Aksi', required=True)
    
    note = fields.Text('Catatan / Keterangan')
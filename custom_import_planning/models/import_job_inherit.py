from odoo import models, fields, api

class ImportJob(models.Model):
    _inherit = 'import.job' 
    # Kita meng-inherit model 'import.job' milik module sebelah
    # Lalu kita suntikkan field 'ls_id' ke dalamnya.

    ls_id = fields.Many2one('import.request.ls', string='Referensi LS', readonly=True, ondelete='restrict')

    # Action untuk tombol Smart Button di Job Order
    def action_view_source_ls(self):
        self.ensure_one()
        if not self.ls_id:
            return
        
        return {
            'name': 'Source LS',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request.ls',
            'view_mode': 'form',
            'res_id': self.ls_id.id, # Langsung buka form LS tersebut
            'target': 'current',
        }
    
class ImportJobLine(models.Model):
    _inherit = 'import.job.line' 
    
    # Kita suntikkan field ini ke Job Line
    # Readonly karena data ini turunan dari LS, tidak boleh diubah sembarangan di Job
    conversion_id = fields.Many2one('import.product.conversion', string='Standar Konversi', readonly=True)
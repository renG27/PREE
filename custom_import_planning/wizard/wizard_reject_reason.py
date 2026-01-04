from odoo import models, fields, api

class ImportPlanningRejectWizard(models.TransientModel):
    _name = 'import.planning.reject.wizard'
    _description = 'Pop-up Alasan Penolakan'

    request_id = fields.Many2one('import.request', string="Request", required=True)
    reason = fields.Text("Alasan Penolakan", required=True)

    def action_reject(self):
        self.ensure_one()
        req = self.request_id
        
        # LOGIKA LOOPING STATUS
        if req.state == 'ls_process':
            # Jika Ditolak saat LS, mundur selangkah ke 'Ready to LS'
            # Agar VO tidak hangus
            target_state = 'vo_done'
            log_type = 'ls'
        else:
            # Jika Ditolak saat VO, mundur total ke 'Draft'
            target_state = 'draft'
            log_type = 'vo'
            
        # 1. Update Status
        req.write({'state': target_state})
        
        # 2. Catat Log
        req.env['import.request.log'].create({
            'request_id': req.id,
            'type': log_type,
            'action': 'reject',
            'note': self.reason
        })
        
        # 3. Post Chatter (Notifikasi Merah)
        req.message_post(body=f"<b style='color:red'>DITOLAK ({log_type.upper()}):</b> {self.reason}")
        
        return {'type': 'ir.actions.act_window_close'}
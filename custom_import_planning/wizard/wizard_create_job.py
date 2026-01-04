from odoo import models, fields, api, _

class ImportPlanningCreateJobWizard(models.TransientModel):
    _name = 'import.planning.create.job.wizard'
    _description = 'Wizard Generate Job'

    request_id = fields.Many2one('import.request', string="Source Request", required=True, readonly=True)
    note = fields.Text("Catatan Handover", default="From Planning Module")

    def action_create_job(self):
        self.ensure_one()
        req = self.request_id
        
        # HANDOVER DATA KE MODUL 'import.job'
        job_vals = {
            'importir_id': req.partner_id.id,  # Aman: sesama import.partner
            'supplier_id': req.supplier_id.id,
            'doc_type': '20', 
            # Sesuaikan nama field di modul import.job Anda jika berbeda
        }
        new_job = self.env['import.job'].create(job_vals)
        new_job.message_post(body=f"Generated from REQ: {req.name}. VO: {req.vo_no}, LS: {req.ls_no}. Note: {self.note}")
        
        # Create Job Line
        line_vals = {
            'job_id': new_job.id,
            'product_id': req.product_id.id, # Aman: sesama import.product
            'description': req.product_id.name,
            'hs_code': req.hs_code,
            'qty': req.qty_request,
            'uom_id': req.uom_id.id, # Aman: sesama import.reference
            'price_unit': 0, 
        }
        self.env['import.job.line'].create(line_vals)
        
        # Copy Dokumen (Mapping ID)
        for doc in req.doc_ids:
            # Mencari tipe dokumen yang sama di import.reference
            # Logika: Kita pakai model yg sama, jadi ID-nya harusnya sama
            # Tapi untuk aman, kita cari berdasarkan CODE
            job_doc_type = self.env['import.reference'].search([('category', '=', 'doc_type'), ('code', '=', doc.type_id.code)], limit=1)
            
            # Asumsi: import.job.document memakai import.reference sebagai type_id
            if job_doc_type:
                self.env['import.job.document'].create({
                    'job_id': new_job.id,
                    'type_id': job_doc_type.id,
                    'doc_no': doc.doc_no,
                    'doc_date': doc.doc_date,
                    'file_upload': doc.file_upload,
                    'file_name': doc.file_name,
                })
            
        req.state = 'done'
        
        return {
            'type': 'ir.actions.act_window',
            'name': 'Job Order Created',
            'res_model': 'import.job',
            'res_id': new_job.id,
            'view_mode': 'form',
            'target': 'current',
        }
from odoo import models, fields, api

class ImportPlanningDashboard(models.Model):
    _name = 'import.planning.dashboard'
    _description = 'Dashboard Overview'

    name = fields.Char('Nama Kartu')
    color = fields.Integer('Warna Kartu', default=0)
    
    card_type = fields.Selection([
        # Baris VO
        ('vo_draft', 'VO Requests'),
        ('vo_approve', 'VO Approvals'),
        ('vo_ready_kso', 'Ready to KSO'),
        ('vo_ready_ls', 'Ready to LS'),
        
        # Baris LS
        ('ls_draft', 'LS Shipments'),
        ('ls_approve', 'LS Approvals'),
        ('ls_ready_surveyor', 'Ready for Surveyor'),
        ('ls_ready_import', 'Ready to Import'),
    ], string='Tipe Kartu')

    # === ANGKA UTAMA (ACTION) ===
    count_records = fields.Integer(string="Main Count", compute='_compute_counts')
    button_label = fields.Char(string="Main Label", compute='_compute_labels')

    # === INFO TAMBAHAN (MONITORING / TULISAN DI LUAR) ===
    count_secondary = fields.Integer(string="Secondary Count", compute='_compute_counts')
    label_secondary = fields.Char(string="Secondary Label", compute='_compute_labels')

    def _compute_labels(self):
        for rec in self:
            # DEFAULT
            main_lbl = 'Items'
            sec_lbl = 'Info'

            # === LOGIC LABEL SESUAI SKENARIO ===
            if rec.card_type == 'vo_draft':
                main_lbl = 'TO PROCESS'   # Draft
                sec_lbl = ' Revisi'        # Info Revisian

            elif rec.card_type == 'vo_approve':
                main_lbl = 'TO APPROVE'   # Submitted
                sec_lbl = ' Validasi Internal' # In Progress

            elif rec.card_type == 'vo_ready_kso':
                main_lbl = 'TO SUBMIT'    # Checked (Siap KSO)
                sec_lbl = ' Proses KSO'    # Submission

            elif rec.card_type == 'vo_ready_ls':
                main_lbl = 'CREATE LS'    # Approved (Open)
                sec_lbl = ' VO Closed'     # Approved (Habis/Final)

            elif rec.card_type == 'ls_draft':
                main_lbl = 'TO PROCESS'   # Draft
                sec_lbl = ' Revisi'        # Info Revisian

            elif rec.card_type == 'ls_approve':
                main_lbl = 'TO VALIDATE'  # Submitted
                sec_lbl = ' In Progress'   # Cek Dokumen Internal

            elif rec.card_type == 'ls_ready_surveyor':
                main_lbl = 'TO SUBMIT'    # Checked (Siap Surveyor)
                sec_lbl = ' Proses Surveyor' # Submission

            elif rec.card_type == 'ls_ready_import':
                main_lbl = 'CREATE JOB'   # Approved (LS Terbit)
                sec_lbl = ' Job Created'   # Done

            rec.button_label = main_lbl
            rec.label_secondary = sec_lbl

    def _compute_counts(self):
        for rec in self:
            main_count = 0
            sec_count = 0
            
            # === BARIS VO ===
            if rec.card_type == 'vo_draft':
                # Main: Draft Baru
                main_count = self.env['import.request'].search_count([('state', '=', 'draft')])
                # Sec: Revisi dari Manager
                sec_count = self.env['import.request'].search_count([('state', '=', 'revision')])

            elif rec.card_type == 'vo_approve':
                # Main: Submitted (Tugas Manager Approve)
                main_count = self.env['import.request'].search_count([('state', '=', 'submitted')])
                # Sec: In Progress (Sedang divalidasi tim lain/internal)
                sec_count = self.env['import.request'].search_count([('state', '=', 'in_progress')])

            elif rec.card_type == 'vo_ready_kso':
                # Main: Checked (Siap dikirim ke KSO)
                main_count = self.env['import.request'].search_count([('state', '=', 'checked')])
                # Sec: Submission (Sudah dikirim, nunggu balasan KSO)
                sec_count = self.env['import.request'].search_count([('state', '=', 'submission')])

            elif rec.card_type == 'vo_ready_ls':
                # Main: Approved & Masih Hidup (Belum Final) -> Bisa Create LS
                main_count = self.env['import.request'].search_count([('state', '=', 'approved'), ('has_final_ls', '=', False)])
                # Sec: Approved & Sudah Final (Selesai)
                sec_count = self.env['import.request'].search_count([('state', '=', 'approved'), ('has_final_ls', '=', True)])

            # === BARIS LS ===
            elif rec.card_type == 'ls_draft':
                # Main: Draft Baru
                main_count = self.env['import.request.ls'].search_count([('state', '=', 'draft')])
                # Sec: Revisi
                sec_count = self.env['import.request.ls'].search_count([('state', '=', 'revision')])

            elif rec.card_type == 'ls_approve':
                # Main: Submitted (Butuh Validasi)
                main_count = self.env['import.request.ls'].search_count([('state', '=', 'submitted')])
                # Sec: In Progress (Sedang dicek internal)
                sec_count = self.env['import.request.ls'].search_count([('state', '=', 'in_progress')])

            elif rec.card_type == 'ls_ready_surveyor':
                # Main: Checked (Siap panggil surveyor)
                main_count = self.env['import.request.ls'].search_count([('state', '=', 'checked')])
                # Sec: Submission (Sedang diperiksa surveyor)
                sec_count = self.env['import.request.ls'].search_count([('state', '=', 'submission')])

            elif rec.card_type == 'ls_ready_import':
                # Main: Approved (LS Terbit) -> Harus segera Create Job Order
                main_count = self.env['import.request.ls'].search_count([('state', '=', 'approved')])
                # Sec: Done (Job Order sudah dibuat)
                sec_count = self.env['import.request.ls'].search_count([('state', '=', 'done')])

            rec.count_records = main_count
            rec.count_secondary = sec_count

    # === ACTION HANDLER (KLIK TOMBOL UTAMA) ===
    def action_open_filtered(self):
        self.ensure_one()
        model = 'import.request'
        domain = []
        ctx = {}

        # Mapping Domain untuk Main Count (Action Utama)
        if self.card_type == 'vo_draft':
            domain = [('state', '=', 'draft')]
            ctx = {'default_state': 'draft'}
        elif self.card_type == 'vo_approve':
            domain = [('state', '=', 'submitted')]
        elif self.card_type == 'vo_ready_kso':
            domain = [('state', '=', 'checked')]
        elif self.card_type == 'vo_ready_ls':
            domain = [('state', '=', 'approved'), ('has_final_ls', '=', False)]
        
        elif self.card_type == 'ls_draft':
            model = 'import.request.ls'
            domain = [('state', '=', 'draft')]
            ctx = {'default_state': 'draft'}
        elif self.card_type == 'ls_approve':
            model = 'import.request.ls'
            domain = [('state', '=', 'submitted')]
        elif self.card_type == 'ls_ready_surveyor':
            model = 'import.request.ls'
            domain = [('state', '=', 'checked')]
        elif self.card_type == 'ls_ready_import':
            model = 'import.request.ls'
            domain = [('state', '=', 'approved')]

        return {
            'name': self.name,
            'type': 'ir.actions.act_window',
            'res_model': model,
            'view_mode': 'tree,form',
            'domain': domain,
            'context': ctx,
            'target': 'current',
        }
    # === ACTION HANDLER: KLIK INFO SEKUNDER (KANAN) ===
    def action_open_secondary(self):
        self.ensure_one()
        model = 'import.request'
        domain = []
        ctx = {}

        # === VO LOGIC (SECONDARY) ===
        if self.card_type == 'vo_draft':
            # Buka Revisi
            domain = [('state', '=', 'revision')]
        
        elif self.card_type == 'vo_approve':
            # Buka In Progress (Validasi Internal)
            domain = [('state', '=', 'in_progress')]
        
        elif self.card_type == 'vo_ready_kso':
            # Buka Submission (Sedang di KSO)
            domain = [('state', '=', 'submission')]

        elif self.card_type == 'vo_ready_ls':
            # Buka VO yang sudah Selesai (Final LS Created)
            domain = [('state', '=', 'approved'), ('has_final_ls', '=', True)]

        # === LS LOGIC (SECONDARY) ===
        elif self.card_type == 'ls_draft':
            model = 'import.request.ls'
            domain = [('state', '=', 'revision')]
        
        elif self.card_type == 'ls_approve':
            model = 'import.request.ls'
            domain = [('state', '=', 'in_progress')]
        
        elif self.card_type == 'ls_ready_surveyor':
            model = 'import.request.ls'
            domain = [('state', '=', 'submission')]
        
        elif self.card_type == 'ls_ready_import':
            model = 'import.request.ls'
            domain = [('state', '=', 'done')]

        return {
            'name': f"{self.name} - {self.label_secondary}",
            'type': 'ir.actions.act_window',
            'res_model': model,
            'view_mode': 'tree,form',
            'domain': domain,
            'context': ctx,
            'target': 'current',
        }
    
    # === ACTION HANDLER (KLIK JUDUL / VIEW ALL) ===
    def action_open_all(self):
        self.ensure_one()
        is_vo = 'vo' in self.card_type
        return {
            'name': 'All Records',
            'type': 'ir.actions.act_window',
            'res_model': 'import.request' if is_vo else 'import.request.ls',
            'view_mode': 'tree,form',
            'target': 'current',
            'context': {'search_default_group_state': 1}
        }
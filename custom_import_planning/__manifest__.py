# -*- coding: utf-8 -*-
{
    'name': 'Import Planning & Pre-Clearance',
    'version': '1.0',
    'category': 'Operations',
    'summary': 'Module Planning untuk Custom Import PLB',
    'description': """
        Modul Add-on untuk Custom Import PLB.
        Menggunakan Custom Model: import.partner, import.product, import.reference.
        
        Fitur:
        1. Master Kuota PI (Dompet Saldo Lartas).
        2. Import Request Workflow (Draft -> VO -> LS -> Ready).
        3. Document Twin Table (Validation).
        4. Handover Wizard ke Job Order (import.job).
    """,
    'author': 'Odoo Developer',
    'depends': ['base', 'custom_import_plb', 'mail'],
    'data': [
        'security/security.xml',          # 1. Security (Group) dibuat dulu
        'security/ir.model.access.csv',   # 2. Hak Akses
        
        'data/ir_sequence_data.xml',
        'data/import_planning_data.xml',
        'data/mail_template_data.xml',
        'data/import_dashboard_data.xml',
        
        'wizard/wizard_create_job.xml',
        'wizard/wizard_reject_reason.xml',
        
        # --- PERUBAHAN: REPORT DIPINDAH KE ATAS SINI ---
        # Report harus dibuat dulu sebelum dipanggil oleh View (Button)
        'report/report_vo_template.xml',
        'report/report_ls_template.xml',
        'report/report_posc_template.xml',
        'report/report_action.xml',       # Action ID dibuat di sini
        
        # --- VIEWS (BARU DIMUAT SETELAHNYA) ---
        'views/import_planning_dashboard.xml',
        'views/import_quota_views.xml',
        'views/import_invoice_views.xml',
        'views/import_payment_views.xml',
        'views/import_request_views.xml', # Sekarang file ini bisa nemu ID report
        'views/import_request_ls_views.xml',
        'views/import_inherit_views.xml',
        'views/import_product_conversion_views.xml',
        'views/import_job_inherit_views.xml',
        'views/import_planning_menus.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
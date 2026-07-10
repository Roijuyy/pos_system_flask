"""Debug - check form validate directly"""
from app import create_app
from extensions import db, bcrypt
from app.models import Branch, Role, Employee

app = create_app('testing')

with app.app_context():
    db.create_all()
    admin_role = Role(role_name='KDS Admin', role_slug='admin', is_system_role=1)
    db.session.add(admin_role)
    db.session.flush()
    branch = Branch(name='KDS Test Branch', location='1 Test St', is_active=1)
    db.session.add(branch)
    db.session.flush()
    pw = bcrypt.generate_password_hash('test1234').decode('utf-8')
    admin = Employee(branch_id=branch.branch_id, full_name='KDS Admin', email='admin@kds.test',
                     password_hash=pw, role_id=admin_role.role_id, is_active=1, email_verified=1)
    db.session.add(admin)
    db.session.commit()

with app.test_client() as client:
    with app.test_request_context('/auth/login', method='POST', data={
        'email': 'admin@kds.test',
        'password': 'test1234',
    }):
        from app.forms.auth_forms import LoginForm
        form = LoginForm()
        print('form.validate():', form.validate())
        print('form.errors:', form.errors)
        print('form.email.data:', form.email.data)
        print('form.password.data:', form.password.data[:3] + '...' if form.password.data else None)

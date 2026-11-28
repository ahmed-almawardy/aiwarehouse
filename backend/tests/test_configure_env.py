import base64
import tempfile
import unittest
from pathlib import Path
from scripts.configure_env import configure, get_value, read_env


class ConfigureEnvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'backend' / 'scripts').mkdir(parents=True)
        (self.root / 'backend' / '.env.example').write_text(
            'APP_ENV=production\nCOOKIE_SECURE=true\nDEV_AUTH_BYPASS=true\n'
            'JWT_SECRET=replace-with-secret\nADMIN_SESSION_SECRET=replace-with-secret\n'
            'SESSION_ENCRYPTION_KEY=invalid-key\nFRONTEND_ORIGINS=http://localhost:8080\n'
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_run_creates_dev_safe_config(self):
        configure(self.root)
        root_lines = read_env(self.root / '.env')
        backend_lines = read_env(self.root / 'backend' / '.env')
        self.assertTrue(get_value(root_lines, 'POSTGRES_PASSWORD'))
        self.assertEqual(get_value(backend_lines, 'APP_ENV'), 'development')
        self.assertEqual(get_value(backend_lines, 'COOKIE_SECURE'), 'false')
        self.assertEqual(get_value(backend_lines, 'DEV_AUTH_BYPASS'), 'false')
        self.assertNotIn('replace-with-', get_value(backend_lines, 'JWT_SECRET'))
        self.assertNotIn('replace-with-', get_value(backend_lines, 'ADMIN_SESSION_SECRET'))
        self.assertEqual(len(base64.urlsafe_b64decode(get_value(backend_lines, 'SESSION_ENCRYPTION_KEY'))), 32)
        self.assertIn('http://localhost:3000', get_value(backend_lines, 'FRONTEND_ORIGINS'))

    def test_preserves_existing_secrets_and_root_password(self):
        (self.root / '.env').write_text('POSTGRES_PASSWORD=custom-db-secret\n')
        (self.root / 'backend' / '.env').write_text(
            'APP_ENV=production\nCOOKIE_SECURE=true\nDEV_AUTH_BYPASS=false\n'
            'JWT_SECRET=custom-jwt\nADMIN_SESSION_SECRET=custom-admin\n'
            'SESSION_ENCRYPTION_KEY=' + base64.urlsafe_b64encode(b'x' * 32).decode() + '\n'
        )
        configure(self.root)
        backend_lines = read_env(self.root / 'backend' / '.env')
        root_lines = read_env(self.root / '.env')
        self.assertEqual(get_value(root_lines, 'POSTGRES_PASSWORD'), 'custom-db-secret')
        self.assertEqual(get_value(backend_lines, 'JWT_SECRET'), 'custom-jwt')
        self.assertEqual(get_value(backend_lines, 'ADMIN_SESSION_SECRET'), 'custom-admin')
        self.assertEqual(get_value(backend_lines, 'APP_ENV'), 'development')
        self.assertEqual(get_value(backend_lines, 'COOKIE_SECURE'), 'false')

if __name__ == '__main__':
    unittest.main()

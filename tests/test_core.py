import base64
import pathlib
import unittest
from app import app
from pawtrack.config import FACE_MATCH_THRESHOLD, ID_TYPES
from pawtrack.services.ocr import parse_fields, run_ocr, scan_id
from pawtrack.services.face import pose
from pawtrack.services.id_face import detect_face_on_id, match_faces
from pawtrack.storage import load
SAMPLE_ID = pathlib.Path(__file__).resolve().parents[1] / 'static/uploads/verification/id_bc2332c077144a2a9716e4db1b51479a.png'
AUTH = 'Basic ' + base64.b64encode(b'pawtrack:pawtracktestonly').decode()
class TestConfig(unittest.TestCase):
    def test_shared_constants(self):
        self.assertEqual(len(ID_TYPES), 4)
        self.assertIn('Philippine National ID', ID_TYPES)
        self.assertGreater(FACE_MATCH_THRESHOLD, 0)
class TestIdentityPrimitives(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = SAMPLE_ID.read_bytes()
    def test_ocr_extracts_all_required_fields(self):
        text, _ = run_ocr(self.img)
        f = parse_fields(text)
        for key in ('full_name', 'date_of_birth', 'id_number', 'address'):
            self.assertTrue(f.get(key), f'{key} was not extracted')
    def test_scan_id_complete(self):
        result = scan_id(self.img, 'Philippine National ID')
        self.assertTrue(result['complete'], result.get('missing'))
    def test_parse_fields_date_formats(self):
        cases = [('01/15/1995', '1995-01-15'), ('15/01/1995', '1995-01-15'),
                 ('1995/01/15', '1995-01-15'), ('15-JAN-95', '1995-01-15'),
                 ('January 15, 1995', '1995-01-15'), ('15 January 1995', '1995-01-15'),
                 ('AUGUST 16, 2006', '2006-08-16'), ('AUGUST 16, ZOO6', '2006-08-16'),
                 ('AUGUST l6, 2006', '2006-08-16'), ('AU6U5T 16, 2006', '2006-08-16'),
                 ('AU6UST l6, ZOO6', '2006-08-16')]
        for value, expected in cases:
            with self.subTest(value=value):
                parsed = parse_fields(f'Petsa ng Kapanganakan/Date of Birth\n{value}\n')
                self.assertEqual(parsed['date_of_birth'], expected)
    def test_dob_is_found_below_label(self):
        text = ('Petsa ng Kapanganakan/Date of Birth\n'
                'PHL\n1234-5678-9012-3456\nAUGUST 16, 2006\n'
                'Tirahan/Address\n1040 BLK 5 LOT 18 VILLA DE LIPA\n')
        self.assertEqual(parse_fields(text)['date_of_birth'], '2006-08-16')
    def test_dob_split_across_lines(self):
        text = ('Petsa ng Kapanganakan/Date of Birth\n'
                'AUGUST 16,\n2006\nTirahan/Address\n1040 BLK 5 LOT 18\n')
        self.assertEqual(parse_fields(text)['date_of_birth'], '2006-08-16')
    def test_address_includes_second_line(self):
        text = ('Tirahan/Address\n1040 BLK 5 LOT 18 VILLA DE LIPA\n'
                'MARAUOY, CITY OF LIPA, BATANGAS\n'
                'Petsa ng Kapanganakan/Date of Birth\nAUGUST 16, 2006\n')
        address = parse_fields(text)['address']
        self.assertIn('MARAUOY', address)
        self.assertIn('BATANGAS', address)
        self.assertNotIn('AUGUST', address)
    def test_address_strips_leading_noise(self):
        text = ('Tirahan/Address\n'
                'i 1080 BLK 5 LOT 18 VILLA DE UP4AMARAUOY CITY OF (2\n')
        address = parse_fields(text)['address']
        self.assertNotIn('4A', address)
        self.assertNotIn('(2', address)
        self.assertTrue(address.startswith('1080'))
        self.assertIn('MARAUOY', address)
        self.assertNotIn(',,', address)
    def test_address_fixes_marauoy_variant(self):
        text = ('Tirahan/Address\n'
                '1040 BLK 5 LOT 18, VILLA DE LIPA T ARAUOY, CITY OF , LIPA, BATANGAS\n')
        address = parse_fields(text)['address']
        self.assertIn('MARAUOY', address)
        self.assertNotRegex(address, r"\bT?ARAUOY\b")
        self.assertNotIn('CITY OF ,', address)
        self.assertNotIn('CITY OF,', address)
        self.assertIn('CITY OF LIPA', address)
    def test_address_recovers_place_from_other_pass(self):
        text = ('Tirahan/Address\n'
                'i 1080 BLK 5 LOT 18 VILLA DE UP4AMARAUOY CITY OF (2\n'
                'Tirahan/Address\nDE LIPAAZMARAUOY, CITY OF\n')
        address = parse_fields(text)['address']
        self.assertIn('Lipa', address)
        self.assertNotIn('4A', address)
        self.assertNotIn('Tirahan', address)
    def test_parse_fields_cleans_ocr_noise(self):
        text = ('Apelyido/Last Name\nNN DELA CRUZ\n'
                'Mga Pangalan/Given Names\n| = 4 JUAN CARLOS %,\n'
                'Gitnang Apelyido/Middle Name\nSANTOS a\n'
                'Petsa ng Kapanganakan/Date of Birth ~\nrandom line\n15-JAN-1995\n'
                'Tirahan/Address\n123 SAMPLE ST., BRGY. TESTING, METRO MANILA Tig\n'
                'ID Number: 1234-5678-9012-3456 |\n')
        parsed = parse_fields(text)
        self.assertEqual(parsed['full_name'], 'JUAN CARLOS SANTOS DELA CRUZ')
        self.assertEqual(parsed['date_of_birth'], '1995-01-15')
        self.assertEqual(parsed['id_number'], '1234-5678-9012-3456')
        self.assertNotIn('Tig', parsed['address'])
        self.assertNotIn('NN', parsed['full_name'])
    def test_face_pose_estimation(self):
        result = pose(self.img)
        self.assertIn('yaw', result)
        self.assertIn('span', result)
    def test_face_detection_and_self_match(self):
        desc, _crop = detect_face_on_id(self.img)
        self.assertTrue(desc)
        matched, score = match_faces(desc, desc)
        self.assertTrue(matched)
        self.assertGreaterEqual(score, FACE_MATCH_THRESHOLD)
class TestPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        cls.user = load('users')[0]
    def setUp(self):
        self.client = app.test_client()
        with self.client.session_transaction() as s:
            s['user_id'] = self.user['user_id']
    def test_main_pages_render(self):
        for path in ['/admin/dashboard', '/animals', '/animals/new', '/settings',
                     '/vaccinations', '/inventory', '/reports', '/analytics',
                     '/sales', '/notifications', '/users']:
            with self.subTest(path=path):
                r = self.client.get(path, headers={'Authorization': AUTH})
                self.assertEqual(r.status_code, 200, f'{path} -> {r.status_code}')
    def test_animal_form_species_driven_breed_select(self):
        response = self.client.get('/animals/new', headers={'Authorization': AUTH})
        self.assertIn(b'<select id="breed" name="breed"', response.data)
        self.assertIn(b'data-current=', response.data)
        self.assertIn(b'var BREEDS', response.data)
        self.assertIn(b"'Labrador Retriever'", response.data)
        self.assertIn(b"'Puspin'", response.data)
        self.assertIn(b'window.pawtrackApplyBreeds', response.data)
        self.assertIn(b'id="owner_mobile_region"', response.data)
        self.assertIn(b'id="owner_mobile_code"', response.data)
    def test_all_analytics_reports_render(self):
        keys = ['species', 'ownership', 'sex', 'breed', 'status', 'monitoring',
                'trends', 'vaccines', 'coverage-species', 'coverage-ownership',
                'inventory-value', 'inventory-alerts', 'vaccine-stock', 'sales']
        for key in keys:
            with self.subTest(key=key):
                r = self.client.get(f'/analytics/report/{key}', headers={'Authorization': AUTH})
                self.assertEqual(r.status_code, 200, f'{key} -> {r.status_code}')
    def test_sales_report_renders_and_exports(self):
        self.client = app.test_client()
        with self.client.session_transaction() as s:
            s['user_id'] = self.user['user_id']
        for path in ['/reports?type=sales', '/reports/export?type=sales&format=csv']:
            with self.subTest(path=path):
                r = self.client.get(path, headers={'Authorization': AUTH})
                self.assertEqual(r.status_code, 200, f'{path} -> {r.status_code}')
class TestUserValidation(unittest.TestCase):
    def test_duplicate_email_is_rejected(self):
        from pawtrack.routes.users import validate_user
        from pawtrack.storage import load
        owner = next((u for u in load('users') if (u.get('email') or '').strip()), None)
        if not owner:
            self.skipTest('No user email in the sample data')
        msg = 'That email is already in use by another account.'
        form = {'username': 'emailcheck', 'full_name': 'Email Check',
                'email': owner['email'].upper(), 'role': 'staff'}
        _, errors = validate_user(form)
        self.assertIn(msg, errors)
        _, own_errors = validate_user(form, existing=owner)
        self.assertNotIn(msg, own_errors)
class TestAnimalBreedValidation(unittest.TestCase):
    def test_standard_and_custom_breeds_are_preserved(self):
        from pawtrack.routes.animals import validate_animal
        for breed in ('Golden Retriever', 'Aspin mix'):
            with self.subTest(breed=breed):
                form = {'animal_name': 'Bella', 'species': 'Dog', 'breed': breed,
                        'sex': 'Unknown', 'ownership_status': 'Stray'}
                validated, errors = validate_animal(form)
                self.assertEqual(errors, [])
                self.assertEqual(validated['breed'], breed)
class TestOwnerPhoneValidation(unittest.TestCase):
    def owner_form(self, phone, region='PH'):
        return {'animal_name': 'Bella', 'species': 'Dog', 'breed': 'Aspin',
                'sex': 'Unknown', 'ownership_status': 'Owned',
                'owner_name': 'Juan Dela Cruz', 'owner_email': 'juan@example.com',
                'owner_mobile': phone, 'owner_mobile_region': region}
    def test_philippine_local_and_international_numbers_normalize_once(self):
        from pawtrack.routes.animals import validate_animal
        for value in ('09171234567', '+639171234567'):
            with self.subTest(value=value):
                validated, errors = validate_animal(self.owner_form(value))
                self.assertEqual(errors, [])
                self.assertEqual(validated['owner_mobile'], '+639171234567')
    def test_selected_country_normalizes_number_and_rejects_invalid_input(self):
        from pawtrack.routes.animals import validate_animal
        validated, errors = validate_animal(self.owner_form('2025550123', 'US'))
        self.assertEqual(errors, [])
        self.assertEqual(validated['owner_mobile'], '+12025550123')
        _, errors = validate_animal(self.owner_form('12345', 'US'))
        self.assertIn('Enter a valid phone number for the selected country.', errors)
    def test_existing_phone_values_select_country_and_keep_local_input(self):
        from pawtrack.phone import phone_input_details
        self.assertEqual(phone_input_details('09171234567'), ('PH', '917 123 4567'))
        self.assertEqual(phone_input_details('+12025550123'), ('US', '202-555-0123'))
        self.assertEqual(phone_input_details('09171234567', 'XX'), ('PH', '917 123 4567'))
class TestIdentityValidation(unittest.TestCase):
    def test_no_id_data_is_stored(self):
        from pawtrack.storage import load
        banned = ('id_number', 'id_type', 'id_full_name', 'id_date_of_birth',
                  'id_address', 'id_expiry_date', 'id_image', 'id_verified_at')
        for user in load('users'):
            for key in banned:
                self.assertNotIn(key, user, f'{key} must not be stored on a user')
if __name__ == '__main__':
    unittest.main(verbosity=2)
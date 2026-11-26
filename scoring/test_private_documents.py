import importlib
import os
from io import StringIO
from unittest import mock
from urllib.parse import parse_qs, urlparse

import cloudinary
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from mixity.testing import TestCase
from scoring.models import Evaluation, QuestionSheet, QuestionSheetType

CREDENTIALS = {
    "CLOUDINARY_CLOUD_NAME": "mixity-test",
    "CLOUDINARY_API_KEY": "123",
    "CLOUDINARY_API_SECRET": "secret",
}


def load_storage_module():
    # Le module de stockage Cloudinary exige des identifiants dès son import.
    with mock.patch.dict(os.environ, CREDENTIALS):
        return importlib.import_module("mixity.storage")


class PrivateStorageTest(SimpleTestCase):
    """Stockage des documents : liens publics par défaut, liens signés et temporaires en mode privé."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.storage = load_storage_module().PrivateRawCloudinaryStorage()

    def setUp(self):
        config = cloudinary.config()
        saved = {key: getattr(config, key, None) for key in ("cloud_name", "api_key", "api_secret")}
        cloudinary.config(cloud_name="mixity-test", api_key="123", api_secret="secret")
        self.addCleanup(lambda: cloudinary.config(**saved))

    @override_settings(PRIVATE_DOCUMENTS=False)
    def test_public_mode_keeps_the_direct_link(self):
        url = self.storage.url("media/pdf_sheets/pdf_abc.pdf")
        self.assertIn("/image/upload/", url)
        self.assertTrue(url.endswith("pdf_abc.pdf"))

    @override_settings(PRIVATE_DOCUMENTS=True)
    def test_private_pdf_link_is_signed_and_expires(self):
        url = self.storage.url("media/pdf_sheets/pdf_abc.pdf")
        parsed = urlparse(url)
        params = parse_qs(parsed.query)
        self.assertTrue(parsed.path.endswith("/image/download"))
        self.assertEqual(params["public_id"], ["pdf_abc"])
        self.assertEqual(params["format"], ["pdf"])
        self.assertEqual(params["type"], ["authenticated"])
        self.assertIn("expires_at", params)
        self.assertIn("signature", params)

    @override_settings(PRIVATE_DOCUMENTS=True)
    def test_private_excel_link_keeps_its_extension(self):
        params = parse_qs(urlparse(self.storage.url("media/sheets/export_x1.xlsx")).query)
        self.assertEqual(params["public_id"], ["export_x1.xlsx"])
        self.assertIn("/raw/download", self.storage.url("export_x1.xlsx"))

    @override_settings(PRIVATE_DOCUMENTS=True)
    def test_private_upload_and_pdf_name_keeps_extension(self):
        response = {"public_id": "pdf_new", "format": "pdf", "resource_type": "image"}
        with mock.patch("cloudinary.uploader.upload", return_value=response) as upload:
            name = self.storage.save("pdf_sheets/pdf.pdf", ContentFile(b"%PDF"))
        self.assertEqual(name, "pdf_new.pdf")
        self.assertEqual(upload.call_args.kwargs["type"], "authenticated")
        self.assertEqual(upload.call_args.kwargs["resource_type"], "image")

    @override_settings(PRIVATE_DOCUMENTS=True)
    def test_missing_private_file(self):
        with mock.patch("cloudinary.api.resource", side_effect=cloudinary.exceptions.NotFound("x")):
            self.assertFalse(self.storage.exists("pdf_gone.pdf"))
        with mock.patch("cloudinary.api.resource", return_value={}):
            self.assertTrue(self.storage.exists("pdf_here.pdf"))

    def test_change_access_moves_the_file_to_authenticated(self):
        with mock.patch("cloudinary.uploader.rename") as rename:
            self.storage.change_access("media/questions_sheets/questionnaire_a.xlsx")
        rename.assert_called_once_with(
            "questionnaire_a.xlsx",
            "questionnaire_a.xlsx",
            type="upload",
            to_type="authenticated",
            resource_type="raw",
            invalidate=True,
        )


class DocumentAccessTest(TestCase):
    """Le questionnaire n'est donné qu'aux utilisateurs ayant des droits sur l'entité."""

    @classmethod
    def setUpTestData(cls):
        business_line = cls.make_business_line("bl", "Secteur", "Sector")
        sheet_type = QuestionSheetType.objects.create(slug="sheet_type", name="Sheet Type")
        sheet = QuestionSheet.objects.create(type=sheet_type, slug="my_sheet", version=0.1)
        structure = cls.make_structure("Ma société", "ma-societe", 100, "Diversity", business_line)
        entity = cls.make_entity(structure.juridic_name, cls.make_entity_level(structure, "Groupe", 0), 100)
        cls.evaluation = Evaluation.objects.create(
            sheet=sheet, entity=entity, questions_sheet="media/questions_sheets/questionnaire_a.xlsx"
        )
        cls.owner = cls.make_user("owner@example.com", "pw", username="owner@example.com")
        cls.make_membership(cls.owner, structure)
        other = cls.make_structure("Autre", "autre", 50, "Diversity", business_line)
        cls.make_entity(other.juridic_name, cls.make_entity_level(other, "Groupe", 0), 50)
        cls.outsider = cls.make_user("outsider@example.com", "pw", username="outsider@example.com")
        cls.make_membership(cls.outsider, other)
        cls.url = reverse("questions_sheet_download", args=[cls.evaluation.pk])

    def test_page_links_to_the_protected_view(self):
        self.assertEqual(self.evaluation.get_questions_sheet_url(), self.url)

    def test_member_gets_the_file(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("questionnaire_a.xlsx", response["Location"])

    def test_outsider_and_anonymous_are_refused(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_command_refuses_without_cloudinary(self):
        with self.assertRaises(CommandError):
            call_command("make_documents_private", "--dry-run", stdout=StringIO())

    def test_command_switches_every_document(self):
        fake = mock.Mock()
        fake.change_access.side_effect = [None, cloudinary.exceptions.NotFound("x")]
        QuestionSheet.objects.filter(pk=self.evaluation.sheet_id).update(export="media/sheets/export_b.xlsx")
        fields = [(Evaluation, "questions_sheet"), (QuestionSheet, "export")]
        out = StringIO()
        with mock.patch(
            "scoring.management.commands.make_documents_private.document_fields", return_value=fields
        ), mock.patch.object(Evaluation._meta.get_field("questions_sheet"), "storage", fake), mock.patch.object(
            QuestionSheet._meta.get_field("export"), "storage", fake
        ):
            call_command("make_documents_private", stdout=out)
        self.assertEqual(fake.change_access.call_count, 2)
        self.assertIn("1 fichier(s) passé(s) en accès privé", out.getvalue())
        self.assertIn("1 introuvable(s)", out.getvalue())

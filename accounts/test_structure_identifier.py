import json

from django.utils.html import escapejs

from accounts.models import Membership, Structure
from mixity.testing import TestCase


class StructureIdentifierTest(TestCase):
    """
    Entreprise sans SIRET ni DUNS (cas d'une société étrangère comme H&H) : les pages
    « Informations de la structure / de l'entité » et « Inviter des collaborateurs »
    la retrouvent par son identifiant Mixity.
    """

    @classmethod
    def setUpTestData(cls):
        business_line = cls.make_business_line("bl", "Secteur", "Sector")
        cls.group = cls.make_structure("H&H World", "hh-world", 3000, "Diversity", business_line)
        Structure.objects.filter(pk=cls.group.pk).update(siret=None, duns=None)
        cls.group.refresh_from_db()
        level0 = cls.make_entity_level(cls.group, "Groupe", 0)
        level1 = cls.make_entity_level(cls.group, "Région", 1)
        cls.main = cls.make_entity("H&H World", level0, 3000)
        cls.region = cls.make_entity("H&H Europe", level1, 500, parent=cls.main)

        cls.owner = cls.make_user("owner@example.com", "pw", username="owner@example.com")
        Membership.objects.create(user=cls.owner, structure=cls.group, is_owner=True)
        cls.staff = cls.make_user("staff@example.com", "pw", username="staff@example.com")
        cls.staff.is_staff = True
        cls.staff.save()

        other = cls.make_structure("Autre", "autre", 50, "Diversity", business_line)
        cls.make_entity("Autre", cls.make_entity_level(other, "Groupe", 0), 50)
        cls.outsider = cls.make_user("outsider@example.com", "pw", username="outsider@example.com")
        Membership.objects.create(user=cls.outsider, structure=other, is_owner=True)

    def post(self, path, **data):
        return self.client.post(f"/api/{path}/", json.dumps(data), content_type="application/json")

    def designation(self):
        # Ce qu'envoie la page pour une entreprise sans SIRET ni DUNS.
        return {"structure": self.group.slug, "siret": "None", "duns": "None"}

    def test_structure_without_siret_nor_duns_is_found_by_its_mixity_id(self):
        self.client.force_login(self.owner)
        response = self.post("get_collaborators", **self.designation())
        self.assertEqual(response.status_code, 200)
        self.assertEqual({e["entity_name"] for e in response.json()}, {"H&H World", "H&H Europe"})
        response = self.post("get_structure_entities", **self.designation())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["label"], "H&H World")

    def test_placeholder_values_do_not_match_a_structure(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.post("get_collaborators", siret="None", duns="undefined").status_code, 404)

    def test_mixity_staff_sees_every_entity_without_membership(self):
        self.client.force_login(self.staff)
        response = self.post("get_collaborators", **self.designation())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 2)

    def test_other_company_is_still_refused(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.post("get_collaborators", **self.designation()).status_code, 403)

    def test_structure_update_by_mixity_id(self):
        self.client.force_login(self.owner)
        response = self.client.patch(
            "/api/update_structure/",
            json.dumps({"structure": self.group.slug, "old_siret": "None", "website": "https://hh.example"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.group.refresh_from_db()
        self.assertEqual(self.group.website, "https://hh.example")

    def test_entity_infos_update_by_structure_owner(self):
        self.client.force_login(self.owner)
        response = self.post(
            "update_entity_infos",
            entity_name="H&H Europe",
            workforce=600,
            phone="0102030405",
            creation_year=2001,
            **self.designation(),
        )
        self.assertEqual(response.status_code, 200)
        self.region.refresh_from_db()
        self.assertEqual(self.region.workforce, 600)

    def test_update_page_gives_the_mixity_id_to_the_page(self):
        self.client.force_login(self.owner)
        response = self.client.get(f"/account/{self.main.slug}/update/structure/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'"slug": "{escapejs(self.group.slug)}"')

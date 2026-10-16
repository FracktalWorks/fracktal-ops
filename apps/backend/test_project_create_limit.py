"""Project creation is rate-limited: on 2026-10-05 one browser tab in a
create -> 404 -> create loop made 5,332 identical projects in 22 minutes."""
import os
import unittest

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")


class ProjectCreateLimit(unittest.TestCase):
    def test_post_projects_carries_the_compute_rate_limit(self):
        from main import app
        from app.api.core.rate_limit import ComputeRateLimit
        route = next(r for r in app.routes if getattr(r, "path", "") == "/api/projects/" and "POST" in getattr(r, "methods", set()))
        limits = [d.call for d in route.dependant.dependencies if isinstance(d.call, ComputeRateLimit)]
        self.assertEqual([(l.route_type, l.fallback_budget) for l in limits], [("project_create", 20)])


if __name__ == "__main__":
    unittest.main()

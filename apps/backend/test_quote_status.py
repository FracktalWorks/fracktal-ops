import pytest
from httpx import AsyncClient
import httpx
from main import app
from app.api.core.db import db
from datetime import datetime

# Setup internal user token helper
import jwt
from datetime import timedelta
from app.api.routes.auth import SECRET_KEY, ALGORITHM

def make_test_jwt(user_id: str, role: str = "customer"):
    payload = {"sub": str(user_id), "role": role, "exp": datetime.utcnow() + timedelta(hours=1)}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

@pytest.mark.asyncio
async def test_quote_status_transitions():
    # Setup test data
    machine = await db.machine.create(data={
        "name": "Test Machine Status",
        "processFamily": "fdm"
    })
    
    quote = await db.quotelineitem.create(data={
        "quantity": 1,
        "calculatedPrice": 100.0,
        "taxAmount": 0.0,
        "shippingPrice": 0.0,
        "status": "draft",
        "machineId": machine.id
    })
    
    quote_id = quote.id

    # Make a token for "internal" role
    token = make_test_jwt(user_id="test-internal-user", role="internal")
    headers = {"Authorization": f"Bearer {token}"}

    # If `_generate_mock_jwt` is not available, we could patch `require_role`.
    # Assuming httpx handles async client
    transport = httpx.ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. POST /send - should succeed and transition to sent
        response = await client.post(f"/api/quotes/{quote_id}/send", headers=headers)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["status"] == "sent"
        assert data["statusUpdatedAt"] is not None
        
        # 2. POST /send again - idempotent, should return 200 and stay sent
        response2 = await client.post(f"/api/quotes/{quote_id}/send", headers=headers)
        assert response2.status_code == 200
        
        # 3. PATCH /status to accepted
        response3 = await client.patch(
            f"/api/quotes/{quote_id}/status", 
            json={"status": "accepted"},
            headers=headers
        )
        assert response3.status_code == 200
        data = response3.json()
        assert data["status"] == "accepted"
        
        # 4. PATCH /status to rejected from accepted (should fail - only sent allows transition to accepted/rejected)
        response4 = await client.patch(
            f"/api/quotes/{quote_id}/status", 
            json={"status": "rejected"},
            headers=headers
        )
        assert response4.status_code == 400
        
        # 5. GET /api/quotes/:id includes the fields
        response5 = await client.get(f"/api/quotes/{quote_id}", headers=headers)
        assert response5.status_code == 200
        data = response5.json()
        assert data["status"] == "accepted"
        assert data["statusUpdatedAt"] is not None

    # Cleanup
    await db.quotelineitem.delete(where={"id": quote_id})
    await db.machine.delete(where={"id": machine.id})

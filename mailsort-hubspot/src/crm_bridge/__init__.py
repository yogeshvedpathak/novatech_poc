"""CRM Bridge — HubSpot integration for Mailsort."""

from crm_bridge.bridge import CRMBridge
from crm_bridge.client import HubSpotClient, HubSpotError
from crm_bridge.models import CRMSyncResult, ContactMatch

__all__ = ["CRMBridge", "HubSpotClient", "HubSpotError", "CRMSyncResult", "ContactMatch"]

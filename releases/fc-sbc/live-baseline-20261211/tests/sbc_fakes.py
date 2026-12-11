import sys
from types import ModuleType


def install():
    """现役部署才有的模块由测试替身提供，误走网络立即失败。"""
    outbound = ModuleType("sports_outbound")
    sys.modules["sports_outbound"] = outbound

    admin = ModuleType("admin_client")
    admin.CID_SBC_ADD = 9971
    admin.CID_SBC = 9625
    admin.CID_PACKS = 9629
    admin.GID_FC27 = 1327
    admin.AdminError = type("AdminError", (RuntimeError,), {})

    class AdminClient:
        @staticmethod
        def model_row(payload):
            return payload["data"]["row"]

    admin.AdminClient = AdminClient
    sys.modules["admin_client"] = admin

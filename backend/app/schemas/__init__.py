from .chat import (ConversationCreate, MemorySettingsPatch)
from .auth import (Credentials, RegistrationRequest, SignUpRequest)
from .merchant import (MerchantCreate, MerchantUpdate)
from .prop import (
    ProductPropReadBase, ProductPropCreate, ProductPropReadFull,
    ProductPropUpdate, BatchWithdrawRequest, StockInRequest, ProductBatchCreate,
    BatchCopyRequest, BatchCopyItem
)
from .product import (
    InventoryProductIn, InventoryVariantIn, ProductApprovalDecline, ProductCreate, ProductReadInlined, ProductUpdate,
)
from .user import (
    UserRoleUpdate, UserAccessUpdate, UserSuperadminUpdate, UserView,
)
from .stock import (
    ProductStockReceive
)
from .sku import (
    MerchantSkuIn, PropMerchantSkuRead,
)


ProductPropReadFull.model_rebuild(_types_namespace={"ProductReadInlined": ProductReadInlined})

__all__ = [
    "ProductPropReadBase",
    "ProductPropReadFull",
    "ProductReadInlined",
    "Credentials",
    "RegistrationRequest",
    "SignUpRequest",
    "MemorySettingsPatch",
    "ConversationCreate",
    "BatchCopyItem",
    "BatchCopyRequest",
    "BatchWithdrawRequest",
    "StockInRequest",
    "ProductBatchCreate",
    "ProductCreate",
    "ProductUpdate",
    "ProductPropCreate",
    "ProductPropUpdate",
    "ProductStockReceive",
    "ProductApprovalDecline",
    "UserView",
    "UserAccessUpdate",
    "UserSuperadminUpdate",
    "UserRoleUpdate",
    "MerchantCreate",
    "MerchantUpdate",
    "PropMerchantSkuRead",
    "MerchantSkuIn",
    "InventoryProductIn",
    "InventoryVariantIn",
]
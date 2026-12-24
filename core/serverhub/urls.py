from . import accounts, groups, inventory, leases, board

urlpatterns = (accounts.urlpatterns + groups.urlpatterns + inventory.urlpatterns
               + leases.urlpatterns + board.urlpatterns)

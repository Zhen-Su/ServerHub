from . import accounts, groups, inventory, leases, board, access

urlpatterns = (accounts.urlpatterns + groups.urlpatterns + inventory.urlpatterns
               + leases.urlpatterns + board.urlpatterns + access.urlpatterns)

from . import accounts, groups, inventory, leases, board, access, sso, sso_ssh

urlpatterns = (accounts.urlpatterns + groups.urlpatterns + inventory.urlpatterns
               + leases.urlpatterns + board.urlpatterns + access.urlpatterns + sso.urlpatterns + sso_ssh.urlpatterns)

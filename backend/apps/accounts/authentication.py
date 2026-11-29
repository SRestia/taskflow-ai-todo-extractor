from rest_framework.authentication import SessionAuthentication


class BusinessSessionAuthentication(SessionAuthentication):
    def authenticate_header(self, request):
        return 'Session realm="TaskFlow"'

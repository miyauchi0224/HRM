from django.contrib import admin
from .models import ApprovalRequest, ApprovalStep, ApprovalTemplate, ApprovalDelegation

admin.site.register(ApprovalTemplate)
admin.site.register(ApprovalRequest)
admin.site.register(ApprovalStep)
admin.site.register(ApprovalDelegation)

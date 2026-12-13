"""The Administration Settings form.

One page holds the system's own details, the monthly charges and the
transaction-fee policy. They are set when the system is installed and edited
occasionally afterwards.

A flat fee belongs to the monthly run, not to the transaction fee. If both a
flat fee and demurrage are set, Close Period End applies the flat fee first and
demurrage on the balance it leaves.
"""

from __future__ import annotations

from decimal import Decimal

from django import forms

FEE_KINDS = [
    ("none", "No transaction fee"),
    ("percent", "Percentage of the transaction"),
]


class CommunitySettingsForm(forms.Form):
    name = forms.CharField(max_length=255, label="System name")
    unit_name = forms.CharField(max_length=64, label="Currency unit")
    contact_name = forms.CharField(max_length=255, required=False, label="Contact name")
    contact_email = forms.EmailField(required=False, label="Email address")
    contact_phone = forms.CharField(max_length=64, required=False, label="Phone number")

    address_line1 = forms.CharField(
        max_length=255, required=False, label="Address line 1"
    )
    address_line2 = forms.CharField(
        max_length=255, required=False, label="Address line 2"
    )
    town = forms.CharField(max_length=255, required=False, label="Town")
    postcode = forms.CharField(max_length=32, required=False, label="Postcode")
    region = forms.CharField(max_length=32, required=False, label="Region")

    monthly_flat_fee_policy = forms.ChoiceField(
        required=False,
        label="Monthly flat fee",
        help_text="Charged once per period, before demurrage.",
    )
    monthly_charge_policy = forms.ChoiceField(
        required=False,
        label="Monthly demurrage",
        help_text="Applied after the flat fee, on the balance it leaves.",
    )

    transaction_fee_kind = forms.ChoiceField(
        choices=FEE_KINDS, label="Transaction fee"
    )
    transaction_fee_rate = forms.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0"),
        max_value=Decimal("100"),
        required=False,
        label="Percentage fee",
    )
    payer_share = forms.IntegerField(
        min_value=0, max_value=100, label="Payer share (%)"
    )
    receiver_share = forms.IntegerField(
        min_value=0, max_value=100, label="Receiver share (%)"
    )

    def __init__(self, *args, flat_policies=(), demurrage_policies=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["monthly_flat_fee_policy"].choices = [
            ("", "No flat fee"),
            *flat_policies,
        ]
        self.fields["monthly_charge_policy"].choices = [
            ("", "No demurrage"),
            *demurrage_policies,
        ]

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("transaction_fee_kind")
        rate = cleaned.get("transaction_fee_rate") or Decimal("0")
        payer = cleaned.get("payer_share")
        receiver = cleaned.get("receiver_share")

        if payer is not None and receiver is not None and payer + receiver != 100:
            raise forms.ValidationError(
                "The payer and receiver shares must add up to 100%."
            )
        if kind == "percent" and rate <= 0:
            raise forms.ValidationError(
                "A percentage fee needs a rate greater than zero."
            )
        return cleaned

    def fee_settings(self) -> dict:
        """The transaction fee values in the units the database stores."""
        cleaned = self.cleaned_data
        rate = cleaned.get("transaction_fee_rate") or Decimal("0")
        return {
            "transaction_fee_kind": cleaned["transaction_fee_kind"],
            "transaction_fee_rate_bps": int(rate * 100),
            "transaction_fee_payer_share_bps": cleaned["payer_share"] * 100,
            "transaction_fee_receiver_share_bps": cleaned["receiver_share"] * 100,
        }

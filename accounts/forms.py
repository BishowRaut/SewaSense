from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from .models import Profile

import re


class RegistrationForm(forms.Form):

    # =========================
    # FULL NAME
    # =========================

    full_name = forms.CharField(
        max_length=100,
        min_length=2
    )


    # =========================
    # USERNAME
    # =========================

    username = forms.CharField(
        max_length=20,
        min_length=3
    )


    # =========================
    # EMAIL
    # =========================

    email = forms.EmailField()


    # =========================
    # PASSWORD
    # =========================

    password = forms.CharField(
        min_length=8,
        widget=forms.PasswordInput
    )


    # =========================
    # PHONE
    # =========================

    phone = forms.CharField(
        max_length=10
    )


    # =========================
    # ADDRESS
    # =========================

    address = forms.CharField(
        max_length=255
    )


    # =========================
    # ROLE
    # =========================

    role = forms.ChoiceField(
        choices=[
            ('customer', 'Customer'),
            ('provider', 'Service Provider'),
        ]
    )


    # =========================
    # FULL NAME VALIDATION
    # =========================

    def clean_full_name(self):

        full_name = self.cleaned_data['full_name'].strip()

        # Replace multiple spaces with one
        full_name = re.sub(
            r'\s+',
            ' ',
            full_name
        )

        # Only letters and spaces
        if not re.fullmatch(
            r'[A-Za-z]+(?: [A-Za-z]+)*',
            full_name
        ):
            raise forms.ValidationError(
                'Enter a valid full name using letters and spaces only.'
            )

        return full_name.title()


    # =========================
    # USERNAME VALIDATION
    # =========================

    def clean_username(self):

        username = self.cleaned_data['username'].strip()


        # 1. Username length

        if not 3 <= len(username) <= 20:

            raise forms.ValidationError(
                'Username must be between 3 and 20 characters.'
            )


        # 2. No spaces

        if ' ' in username:

            raise forms.ValidationError(
                'Username must not contain spaces.'
            )


        # 3. Only letters, numbers and underscore

        if not re.fullmatch(
            r'[A-Za-z0-9_]+',
            username
        ):

            raise forms.ValidationError(
                'Username can contain only letters, '
                'numbers, and underscores.'
            )


        # 4. DATABASE UNIQUENESS CHECK

        if User.objects.filter(
            username__iexact=username
        ).exists():

            raise forms.ValidationError(
                'Username already exists. '
                'Please choose another username.'
            )


        return username


    # =========================
    # EMAIL VALIDATION
    # =========================

    def clean_email(self):

        email = self.cleaned_data['email'].strip().lower()


        # Required email format

        email_pattern = (
            r'^[a-zA-Z0-9._%+-]+'
            r'@[a-zA-Z0-9.-]+'
            r'\.[a-zA-Z]{2,}$'
        )

        if not re.fullmatch(
            email_pattern,
            email
        ):

            raise forms.ValidationError(
                'Enter a valid email address.'
            )


        # DATABASE UNIQUENESS CHECK

        if User.objects.filter(
            email__iexact=email
        ).exists():

            raise forms.ValidationError(
                'This email is already registered.'
            )


        return email


    # =========================
    # PASSWORD VALIDATION
    # =========================

    def clean_password(self):

        password = self.cleaned_data['password']


        # At least one letter

        if not re.search(
            r'[A-Za-z]',
            password
        ):

            raise forms.ValidationError(
                'Password must contain at least one letter.'
            )


        # At least one number

        if not re.search(
            r'\d',
            password
        ):

            raise forms.ValidationError(
                'Password must contain at least one number.'
            )


        # At least one symbol

        if not re.search(
            r'[^A-Za-z0-9]',
            password
        ):

            raise forms.ValidationError(
                'Password must contain at least one symbol.'
            )


        # Django's built-in password validation

        validate_password(password)


        return password


    # =========================
    # PHONE VALIDATION
    # =========================

    def clean_phone(self):

        phone = self.cleaned_data['phone'].strip()


        # Exactly 10 digits

        if not re.fullmatch(
            r'\d{10}',
            phone
        ):

            raise forms.ValidationError(
                'Phone number must contain exactly 10 digits.'
            )


        # DATABASE UNIQUENESS CHECK

        if Profile.objects.filter(
            phone=phone
        ).exists():

            raise forms.ValidationError(
                'This phone number is already registered.'
            )


        return phone


    # =========================
    # ADDRESS VALIDATION
    # =========================

    def clean_address(self):

        address = self.cleaned_data['address'].strip()

        # Normalize multiple spaces

        address = re.sub(
            r'\s+',
            ' ',
            address
        )


        if len(address) < 2:

            raise forms.ValidationError(
                'Please enter a valid address.'
            )


        return address


    # =========================
    # ROLE VALIDATION
    # =========================

    def clean_role(self):

        role = self.cleaned_data['role']


        if role not in [
            'customer',
            'provider'
        ]:

            raise forms.ValidationError(
                'Please select Customer or Service Provider.'
            )


        return role

# Import the two functions we want to test
from app.core.security import hash_password, verify_password


# Test 1: check that the password is really turned into a hash
def test_password_is_hashed():
    # The plain password we will use for this test
    password = "MySecret123"

    # Hash the password
    hashed_password = hash_password(password)

    # The hash must not be the same as the plain password
    assert hashed_password != password
    # Argon2 hashes always start with "$argon2", so this confirms the right algorithm was used
    assert hashed_password.startswith("$argon2")


# Test 2: check that the correct password is accepted
def test_correct_password_is_verified():
    # The plain password we will use for this test
    password = "MySecret123"

    # Hash the password, like we would when saving a new user
    hashed_password = hash_password(password)

    # Checking the same password against its hash must return True
    assert verify_password(password, hashed_password) is True


# Test 3: check that a wrong password is rejected
def test_wrong_password_is_rejected():
    # The real password that was used to create the hash
    password = "MySecret123"

    # Hash the real password
    hashed_password = hash_password(password)

    # Checking a different password against the hash must return False
    assert verify_password("WrongPassword", hashed_password) is False

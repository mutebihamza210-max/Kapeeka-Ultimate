# Production start

Run this from PowerShell before launching `start_prod.bat`:

```powershell
$env:SECRET_KEY = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(48))
$env:BOOTSTRAP_ADMIN_USERNAME = "school-admin"
$env:BOOTSTRAP_ADMIN_PASSWORD = Read-Host "Choose a long initial administrator password"
```

On the first production start, the launcher backs up both databases and photos, rotates the known starter account passwords once, and creates or updates the administrator from those environment values. After that first start, remove `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD` from the environment; the admin can change its password in the portal. The launcher runs the portals against shared `kapeeka.db`. The separate SMS Core lab database is deliberately not started in production.

The `SECRET_KEY` value must be reused on later starts so sessions remain valid. The launcher enables secure cookies, so serve the apps through HTTPS. Set `ANDROID_PACKAGE_NAME` and `ANDROID_SHA256_FINGERPRINT` when configuring the Android app association.

The SMS Core lab can be launched locally with `start_all.bat`; it uses the separate `kapeeka_sms.db` database.

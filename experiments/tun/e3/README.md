# Test 3: your steps

Run these in PowerShell, one at a time. Steps 2 and 5 change your Pi; nothing else does.

**About the test key:** it has no passphrase, so delete it after the test. On the Pi it is limited to port
forwarding (no shell), but while it exists, whoever has the file could forward connections through your Pi.

## 1. Make a test key on this PC

Press **Enter** twice when asked for a passphrase. If it asks to overwrite a file, answer **n** and stop.

```powershell
ssh-keygen -t ed25519 -C droxy-test -f "$env:USERPROFILE\.ssh\droxy_test"
```

## 2. Add its public half to the Pi (changes the Pi)

This first keeps a copy of the Pi's key list, then adds one line. It does not remove any key.

```powershell
$pub = (Get-Content "$env:USERPROFILE\.ssh\droxy_test.pub" -Raw).Trim(); ssh swr@192.168.1.69 "cp -p ~/.ssh/authorized_keys ~/.ssh/authorized_keys.before-droxy-test && printf '\n%s\n' 'restrict,port-forwarding $pub' >> ~/.ssh/authorized_keys && tail -n 1 ~/.ssh/authorized_keys | cut -c1-45"
```

It should print a line starting `restrict,port-forwarding ssh-ed25519`.

## 3. Check your normal tunnel still signs in

```powershell
ssh -o BatchMode=yes swr@192.168.1.69 "echo normal sign-in works"
```

## 4. Run the test

Leave your usual tunnel running and the VPN off. Claude can run this once you say the key is added, or you can:

```powershell
python -B REDACTED\experiments\tun\e3\ssh_probe.py
```

## 5. Remove the test key (changes the Pi)

Removes only lines ending in `droxy-test`.

```powershell
ssh swr@192.168.1.69 "sed -i '/ droxy-test$/d' ~/.ssh/authorized_keys && ! grep -q 'droxy-test$' ~/.ssh/authorized_keys && echo test key removed"
```

```powershell
Remove-Item "$env:USERPROFILE\.ssh\droxy_test", "$env:USERPROFILE\.ssh\droxy_test.pub"
```

If anything goes wrong with signing in, the Pi's earlier list is in `~/.ssh/authorized_keys.before-droxy-test`.
Keep any open Pi session until step 3 has passed.

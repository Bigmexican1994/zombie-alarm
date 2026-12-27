# Security

The tool reads and never writes, except for its own log and state in `%LOCALAPPDATA%\zombie-alarm` when you use the alarm. It needs no admin rights, opens no network connection and loads no driver.

`tests/driver/` holds test drivers that are broken on purpose. They are source code only, they are never installed by anything in this repo, and they belong in a throwaway virtual machine.

Found a way to make it do harm? Please use [private reporting](https://github.com/Bigmexican1994/zombie-alarm/security/advisories/new) instead of a public issue.

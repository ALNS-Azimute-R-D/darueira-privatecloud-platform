# PKI do lab: Darueira Lab Root CA 2026-12 e o wildcard dos tenants

Origem: item 63. O certificado antigo (`Darueira Enterprise Root CA`, Secret `darueira-wildcard-tls`) não cobre
`*.darueira-tnt-swfabrik-europe/latam…`, e a chave da CA antiga não existe mais. Por isso foi criada uma CA nova.

## O que existe
- `scripts/issue_lab_pki.sh` (idempotente): cria a CA (RSA 4096, 10 anos) e um wildcard (RSA 2048, 825 dias, 31 SANs: corpshared, acme,
  swfabrik-europe/latam, `darueira-tnt-*` e curtos, nip.io/sslip.io/.local, IPs) e publica o Secret
  `drr-corpshared-plat/darueira-tenant-wildcard-tls` (`tls.crt`, `tls.key`, `ca.crt`). Reemite sozinho se faltar <60 dias ou se a lista de SANs mudar.
- **Chaves ficam fora do git**: `~/.config/darueira/pki/` (700/600), com `root-ca.key`. **Já entra no backup cifrado** (`scripts/backup_offsite_qosmio.sh`, arquivo `pki.tar.gpg`; `ONLY=pki` gera só ele). Sem a chave não há como reemitir.
  Só o certificado público vai ao repo: `platform/pki/darueira-lab-root-ca-2026-12.crt` (cópia também em `~/.config/darueira/darueira-lab-root-ca-2026-12.pem`).
- APISIX (`scripts/bootstrap_apisix_routes.py`, `make bootstrap-apisix`): `ssls/1` = certificado antigo só para corpshared/acme/`*.127.0.0.1.nip.io`;
  `ssls/2` = certificado novo para os SNIs dos tenants swfabrik (europe e latam).

## Fase 1 (feita): só os tenants usam a CA nova
Nada que confia na CA antiga (temporal, jsreport, stalwart, forgejo…) é afetado. Falta cada navegador/máquina **confiar na CA nova**:

```bash
# sistema (Linux Mint / curl / git):
sudo cp platform/pki/darueira-lab-root-ca-2026-12.crt /usr/local/share/ca-certificates/darueira-lab-root-ca-2026-12.crt
sudo update-ca-certificates
# Chrome/Chromium (usa o NSS do usuário; sem sudo):
certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n "Darueira Lab Root CA 2026-12" -i platform/pki/darueira-lab-root-ca-2026-12.crt
# Firefox: Configurações > Privacidade e segurança > Certificados > Importar (marcar "identificar sites")
```
Conferir a impressão digital antes de confiar: SHA-256 `A7:FD:2B:08:71:29:D8:8F:61:99:E0:73:16:D0:D1:26:40:3C:30:77:D2:F9:2C:0C:93:5D:E3:FB:7C:C9:C3:75`.

## Fase 2 (pendente, exige reiniciar consumidores)
Migrar o corpshared também para a CA nova e aposentar `tls-secret.yaml` (que **versiona a chave privada** antiga):
1. trocar `ssls/1` para o certificado novo (uma lista de SNIs só);
2. montar o `ca.crt` novo (ou um bundle antigo+novo) nos consumidores: temporal, jsreport, central-minio, stalwart, webmail, forgejo, backstage (`backstage-root-ca`), apache-nifi;
3. reiniciar esses consumidores (leem a CA só no início);
4. remover `tls-secret.yaml` do `kustomization.yaml` e do histórico se o repo for público; revogar a CA antiga das máquinas.

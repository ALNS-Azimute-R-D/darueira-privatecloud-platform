from lib import *

def d_landscape():
    f = Flow(900, 350, "Mapa do IAM: fonte de verdade de RH alimenta a governança, que provisiona diretório e provedor de identidade, que autenticam as aplicações; PAM e logs ficam ao lado")
    f.box(10, 30, 140, 70, ["Fonte de verdade", "RH (Workday, SAP SF)", "atributos, datas"], "bx src")
    f.box(225, 30, 170, 70, ["IGA / Governança", "JML, certificação, SoD", "roles, workflows"], "bx hl")
    f.box(470, 30, 170, 70, ["IdP / Diretório", "AuthN, SSO, MFA", "Okta, Entra, Keycloak"], "bx")
    f.box(715, 30, 175, 70, ["Aplicações", "SAML, OIDC, SCIM", "autorização local"], "bx")
    f.arrow(150, 65, 225, 65, "evento")
    f.arrow(395, 65, 470, 65, "contas")
    f.arrow(640, 65, 715, 65, "tokens")
    f.poly([(310,100),(310,135),(802,135),(802,100)], "SCIM / API / conector", 640, 129, dash=True)
    f.box(225, 175, 170, 64, ["PAM", "cofre, JIT, sessões", "contas privilegiadas"], "bx warn")
    f.box(470, 175, 170, 64, ["Policy / AuthZ", "RBAC, ABAC, ReBAC", "OPA, OpenFGA, Cedar"], "bx")
    f.box(225, 265, 415, 52, ["Logs e eventos de identidade", "SIEM, data lake, detecção de anomalia, evidência de auditoria"], "bx src")
    f.arrow(310, 239, 310, 265)
    f.arrow(555, 239, 555, 265)
    f.arrow(555, 100, 555, 175, "decisão", lx=585, ly=160)
    f.text(10, 340, "Analista opera, Engenheiro constrói, Arquiteto desenha.", "cap", "start")
    return fig(f.render(), "Onde cada peça fica. O trabalho do Engenheiro está nas setas: eventos de RH, conectores SCIM/API e logs.")

def d_oidc():
    s = seq("Fluxo Authorization Code com PKCE entre navegador, aplicação, provedor de identidade e API",
        ["Usuário / Browser", "App (client)", "IdP (AuthZ server)", "API (resource)"],
        [(1,1,"gera code_verifier + challenge"),
         (0,1,"abre o app"),
         (1,0,"302 → /authorize","dash"),
         (0,2,"GET /authorize?code_challenge&state&nonce"),
         (2,0,"login + MFA + consentimento","dash"),
         (2,0,"302 redirect_uri?code=…&state=…","dash"),
         (0,1,"entrega code + state"),
         (1,2,"POST /token (code + code_verifier)"),
         (2,1,"id_token + access_token + refresh","dash"),
         (1,1,"valida iss, aud, exp, nonce, assinatura"),
         (1,3,"GET /api  Authorization: Bearer AT"),
         (3,1,"200 (valida AT: JWKS ou introspecção)","dash")])
    return fig(s, "PKCE prova que quem troca o code é quem iniciou o fluxo: o IdP compara SHA256(code_verifier) com o code_challenge enviado no passo 4. O state protege contra CSRF; o nonce liga o id_token à sessão.")

def d_saml():
    s = seq("Fluxo SAML SP-initiated com POST binding",
        ["Usuário / Browser", "SP (aplicação)", "IdP"],
        [(0,1,"GET /recurso protegido"),
         (1,0,"302 + AuthnRequest (Redirect)","dash"),
         (0,2,"GET /sso?SAMLRequest=…"),
         (2,2,"autentica (senha, MFA, sessão)"),
         (2,0,"form auto-POST com SAMLResponse","dash"),
         (0,1,"POST /acs (SAMLResponse)"),
         (1,1,"valida assinatura, Audience, tempo"),
         (1,0,"cria sessão local, 302 /recurso","dash")], col=270)
    return fig(s, "Na validação do SP (passo 7) verifique: assinatura do IdP (cert do metadata), Destination/Recipient = ACS, Audience = entityID do SP, NotBefore/NotOnOrAfter, InResponseTo = ID do AuthnRequest, e rejeite replay do Assertion ID.")

def d_scim():
    s = seq("Provisionamento SCIM entre o cliente (IGA ou IdP) e a aplicação (servidor SCIM)",
        ["SCIM client (IGA / IdP)", "App (SCIM server)"],
        [(0,1,"GET /Users?filter=userName eq \"ana@x\""),
         (1,0,"200 totalResults=0","dash"),
         (0,1,"POST /Users  (JOINER)"),
         (1,0,"201 + id (ID interno da app)","dash"),
         (0,1,"PATCH /Users/{id}  replace department  (MOVER)"),
         (1,0,"200","dash"),
         (0,1,"PATCH /Users/{id}  active=false  (LEAVER)"),
         (1,0,"200 (conta desativada, não apagada)","dash"),
         (0,1,"DELETE /Users/{id}  (após retenção)"),
         (1,0,"204","dash")], col=330)
    return fig(s, "O client guarda o id devolvido pela app (externalId do lado dele) e faz reconciliação periódica com GET + filter. Desativar antes de apagar mantém a trilha de auditoria.")

def d_kerberos():
    s = seq("Fluxo Kerberos: TGT e ticket de serviço",
        ["Cliente", "KDC (AS + TGS)", "Serviço"],
        [(0,1,"AS-REQ (usuário)"),
         (1,0,"AS-REP: TGT + chave de sessão","dash"),
         (0,1,"TGS-REQ (TGT + serviço alvo)"),
         (1,0,"TGS-REP: ticket de serviço","dash"),
         (0,2,"AP-REQ (ticket + authenticator)"),
         (2,0,"AP-REP (autenticação mútua)","dash")], col=270)
    return fig(s, "A senha nunca trafega: a chave derivada dela cifra a resposta do AS. Depende de relógios sincronizados (±5 min) e de SPN corretos; falha típica é DNS/SPN errado.")

def d_jml():
    f = Flow(900, 330, "Ciclo Joiner, Mover, Leaver acionado por eventos do sistema de RH")
    f.box(10, 130, 150, 70, ["RH (fonte de verdade)", "evento + atributos"], "bx src")
    f.box(230, 20, 190, 80, ["JOINER", "conta, grupos birthright", "licenças, MFA, e-mail"], "bx ok")
    f.box(230, 125, 190, 80, ["MOVER", "recalcula acesso", "remove o antigo, adiciona o novo"], "bx hl")
    f.box(230, 230, 190, 80, ["LEAVER", "desativa na hora, revoga sessões", "tokens, chaves, devices"], "bx warn")
    f.poly([(160,165),(195,165),(195,60),(230,60)])
    f.arrow(160,165,230,165)
    f.poly([(160,165),(195,165),(195,270),(230,270)])
    f.box(500, 20, 190, 80, ["Regras", "atributo → role → entitlement", "birthright vs. solicitado"], "bx")
    f.box(500, 125, 190, 80, ["Aprovação e SoD", "gestor, dono do recurso", "checagem de conflito"], "bx")
    f.box(500, 230, 190, 80, ["Retenção", "desativa → arquiva", "apaga após o prazo legal"], "bx")
    f.arrow(420,60,500,60); f.arrow(420,165,500,165); f.arrow(420,270,500,270)
    f.box(750, 80, 140, 150, ["Alvos", "IdP / AD / Entra", "SaaS via SCIM", "APIs custom", "cloud (AWS)"], "bx")
    f.arrow(690,60,750,110); f.arrow(690,165,750,155); f.arrow(690,270,750,200)
    return fig(f.render(), "Mover é o caso difícil: sem remover o acesso antigo surge privilege creep. Leaver precisa ser rápido e completo, inclusive sessões e tokens já emitidos.")

def d_cert():
    f = Flow(900, 190, "Campanha de certificação de acesso: escopo, revisão, remediação e evidência")
    xs = [10, 190, 370, 550, 730]
    titles = [("1. Escopo", "apps, populações", "gatilho: periódico ou evento"),
              ("2. Coleta", "snapshot de acessos", "dono, último uso, risco"),
              ("3. Revisão", "gestor / dono do app", "manter ou revogar"),
              ("4. Remediação", "revogar via conector", "prazo + escalonamento"),
              ("5. Evidência", "quem, o quê, quando", "relatório para auditoria")]
    for x, (a, b, c) in zip(xs, titles):
        f.box(x, 50, 160, 80, [a, b, c], "bx hl" if a.startswith("3") else "bx")
    for i in range(4): f.arrow(xs[i] + 160, 90, xs[i+1], 90)
    f.text(450, 165, "Itens sem decisão no prazo: revogar por padrão (fail closed) ou escalar. Revisor não aprova o próprio acesso.", "cap")
    return fig(f.render(), "Certificação prova que o acesso é apropriado. A etapa 5 é o produto: a trilha de decisões que o auditor lê.")

def d_grants():
    f = Flow(900, 320, "Árvore de decisão para escolher o grant type do OAuth 2.0")
    f.box(330, 10, 240, 40, ["Há um usuário envolvido?"], "bx hl")
    f.box(70, 90, 240, 40, ["O cliente tem navegador e UI?"], "bx hl")
    f.box(600, 90, 260, 54, ["Client Credentials", "máquina para máquina"], "bx ok")
    f.arrow(380,50,190,90,"sim",lx=262,ly=62); f.arrow(520,50,730,90,"não",lx=650,ly=62)
    f.box(10, 190, 230, 64, ["Authorization Code + PKCE", "web, SPA, mobile"], "bx ok")
    f.box(260, 190, 200, 64, ["Device Code", "TV, CLI, IoT"], "bx ok")
    f.arrow(150,130,125,190,"sim",lx=110,ly=165); f.arrow(250,130,340,190,"não",lx=315,ly=165)
    f.box(520, 190, 340, 64, ["Serviço age em nome do usuário?", "Token Exchange (RFC 8693) / On-Behalf-Of"], "bx")
    f.arrow(730,144,690,190,"cadeia de serviços",lx=770,ly=172)
    f.text(450, 295, "Evite: Implicit e Resource Owner Password (removidos no OAuth 2.1). Refresh token só com rotação e armazenamento seguro.", "cap")
    return fig(f.render(), "Regra de bolso: usuário com browser usa Code + PKCE, sem usuário usa Client Credentials, sem browser usa Device Code.")

def d_recon():
    f = Flow(900, 250, "Laço de reconciliação de um conector: estado desejado, estado real, diferença, aplicação e verificação")
    f.box(10, 30, 170, 64, ["Estado desejado", "RH + regras + roles"], "bx src")
    f.box(10, 150, 170, 64, ["Estado real", "GET na app (paginado)"], "bx src")
    f.box(260, 85, 150, 64, ["Diff", "criar / alterar / remover"], "bx hl")
    f.box(490, 85, 170, 64, ["Aplicar", "idempotente + backoff"], "bx")
    f.box(740, 85, 150, 64, ["Verificar", "ler de volta"], "bx ok")
    f.arrow(180,62,260,105); f.arrow(180,182,260,130); f.arrow(410,117,490,117); f.arrow(660,117,740,117)
    f.poly([(815,149),(815,225),(95,225),(95,214)], "falha: fila de retry, alerta, métrica", 455, 218, dash=True)
    f.text(455, 68, "429 / 5xx: exponential backoff com jitter, respeitar Retry-After; sem apagar quando a leitura falhou.", "cap")
    return fig(f.render(), "Conector confiável é um laço de reconciliação, não um script de uma passada. Idempotência e leitura de volta tornam o retry seguro.")

def d_zt():
    f = Flow(900, 270, "Zero Trust no laboratório: Envoy como PEP, OPA como PDP, OpenFGA para relações e SPIFFE para identidade de workload")
    f.box(10, 100, 130, 60, ["Cliente", "JWT do usuário"], "bx src")
    f.box(210, 90, 180, 80, ["Envoy (PEP)", "ext_authz, fail-closed", "timeout 250 ms"], "bx hl")
    f.box(210, 200, 180, 56, ["Workload", "SVID SPIFFE (mTLS)"], "bx ok")
    f.box(470, 90, 160, 80, ["OPA (PDP)", "Rego, bundle", "decisão allow/deny"], "bx")
    f.box(700, 40, 190, 64, ["OpenFGA (ReBAC)", "relações: owner, member"], "bx")
    f.box(700, 150, 190, 64, ["IdP (Keycloak / Clavex)", "AuthN, OIDC, federação"], "bx")
    f.arrow(140,130,210,130,"request")
    f.arrow(390,130,470,130,"check?")
    f.arrow(630,110,700,80,"relação?",lx=655,ly=78)
    f.arrow(630,150,700,180,"claims/JWKS",lx=650,ly=186)
    f.arrow(300,170,300,200,"mTLS",lx=325,ly=190)
    return fig(f.render(), "Padrão PEP/PDP: quem aplica a regra (Envoy) é separado de quem decide (OPA). Mesma ideia de um IAM corporativo, em Kubernetes.")

def d_career():
    f = Flow(900, 190, "Trajetória de carreira em IAM: Analista, Engenheiro, Engenheiro Sênior, Arquiteto")
    xs = [10, 235, 460, 685]
    t = [("IAM Analyst", "opera o processo", "“a pessoa tem o acesso certo?”"),
         ("IAM Engineer", "constrói e integra", "“como automatizar acesso seguro?”"),
         ("Senior IAM Engineer", "dono da plataforma", "“como isso escala e sobrevive?”"),
         ("IAM Architect", "desenha o sistema", "“como a identidade funciona na empresa?”")]
    for i,(x,(a,b,c)) in enumerate(zip(xs,t)):
        f.box(x, 40, 205, 90, [a,b,c], "bx hl" if i==2 else "bx")
        if i<3: f.arrow(x+205, 85, xs[i+1], 85)
    f.text(450, 165, "Cada degrau amplia a responsabilidade: de tarefas, para soluções, para decisões de nível empresa.", "cap")
    return fig(f.render(), "A progressão é de tarefas para soluções e de soluções para decisões de nível empresa.")

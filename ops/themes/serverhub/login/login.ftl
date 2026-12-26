<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="referrer" content="no-referrer">
  <title>统一身份登录 · ServerHub</title>
  <link rel="icon" type="image/svg+xml" href="${url.resourcesPath}/logo.svg">
  <link rel="stylesheet" href="${url.resourcesPath}/serverhub.css">
  <script defer src="${url.resourcesPath}/serverhub.js"></script>
</head>
<body>
  <main aria-labelledby="heading">
    <header>
      <div class="brand"><img src="${url.resourcesPath}/logo.svg" alt="" width="33" height="33">ServerHub</div>
      <h1 id="heading">统一身份登录</h1>
    </header>
    <#assign invalid = messagesPerField.existsError('username', 'password')>
    <form id="kc-form-login" action="${url.loginAction}" method="post">
      <#if invalid || message?has_content>
        <p role="alert" id="feedback" <#if !invalid && message.type != 'error'>class="notice"</#if>>
          <#if invalid>工号或密码错误，请重新输入。
          <#elseif message.type == 'error'>暂时无法登录，请稍后重试或联系管理员。
          <#else>请重新登录以继续。</#if>
        </p>
      </#if>
      <#if !usernameHidden??>
        <label for="username">工号</label>
        <div class="control">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="7.5" r="4"/>
            <path d="M4.5 21v-1.5c0-3.4 3-5.5 7.5-5.5s7.5 2.1 7.5 5.5V21"/>
          </svg>
          <input id="username" name="username" type="text" value="${login.username!''}"
            autocomplete="username" autocapitalize="none" spellcheck="false"
            placeholder="请输入工号" required autofocus
            <#if invalid>aria-invalid="true" aria-describedby="feedback"</#if>>
        </div>
      </#if>
      <label for="password">密码</label>
      <div class="control">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <rect x="4" y="10" width="16" height="11" rx="2.5"/>
          <path d="M7.5 10V7a4.5 4.5 0 1 1 9 0v3M12 14.5v2"/>
        </svg>
        <input id="password" name="password" type="password" autocomplete="current-password"
          placeholder="请输入密码" required <#if usernameHidden??>autofocus</#if>
          <#if invalid>aria-invalid="true" aria-describedby="feedback"</#if>>
        <button hidden type="button" id="visibility" aria-label="显示密码" aria-controls="password">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"/>
            <circle cx="12" cy="12" r="3"/>
            <path class="slash" d="M3 3l18 18"/>
          </svg>
        </button>
      </div>
      <input type="hidden" name="credentialId" value="${auth.selectedCredential!''}">
      <button type="submit" id="kc-login" name="login">登录</button>
    </form>
  </main>
</body>
</html>

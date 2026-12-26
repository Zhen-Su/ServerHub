const toggle = document.getElementById('visibility')
const password = document.getElementById('password')
toggle.hidden = false
toggle.addEventListener('click', () => {
  const visible = password.type === 'password'
  password.type = visible ? 'text' : 'password'
  toggle.setAttribute('aria-label', visible ? '隐藏密码' : '显示密码')
})

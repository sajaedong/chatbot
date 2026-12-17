// Use only Firebase Web app settings. Never put a service account key here.
const COUNSEL_FIREBASE = {projectId:'', apiKey:''};

function makeCounselCloud(config, fetcher = fetch) {
  const configured = /^[a-z0-9-]+$/.test(config.projectId) && Boolean(config.apiKey);
  const enc = encodeURIComponent;
  const key = enc(config.apiKey);
  const db = `https://firestore.googleapis.com/v1/projects/${enc(config.projectId)}/databases/(default)/documents`;
  let session = null;

  async function api(url, options) {
    const response = await fetcher(url, {...options, cache:'no-store'});
    const body = await response.json().catch(()=>({}));
    if (!response.ok) {
      const code = body.error?.message || body.error?.status || '';
      if (/OPERATION_NOT_ALLOWED|CONFIGURATION_NOT_FOUND|API_KEY_INVALID/.test(code)) throw Error('Firebase 로그인 설정을 확인해 주세요.');
      if (response.status === 401 || /INVALID_LOGIN_CREDENTIALS|INVALID_PASSWORD|EMAIL_NOT_FOUND/.test(code)) throw Error('이메일·비밀번호를 확인하거나 다시 로그인해 주세요.');
      if (response.status === 403) throw Error('클라우드 접근이 거부됐습니다. 이메일 인증 및 Firestore 규칙을 확인해 주세요.');
      if (response.status === 404) throw Error('Firestore 데이터베이스 또는 Firebase 프로젝트 설정을 확인해 주세요.');
      if (/EMAIL_EXISTS/.test(code)) throw Error('이미 가입한 이메일입니다. 로그인해 주세요.');
      if (/WEAK_PASSWORD/.test(code)) throw Error('비밀번호를 8자 이상으로 설정해 주세요.');
      throw Error(`클라우드 요청 실패 (HTTP ${response.status})`);
    }
    return body;
  }

  function auth(endpoint, body) {
    if (!configured) throw Error('Firebase 연결 설정이 필요합니다.');
    return api(`https://identitytoolkit.googleapis.com/v1/accounts:${endpoint}?key=${key}`, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
    });
  }

  async function signIn(email, password) {
    const result = await auth('signInWithPassword', {email,password,returnSecureToken:true});
    const account = await auth('lookup',{idToken:result.idToken});
    if (!account.users?.[0]?.emailVerified) throw Error('이메일 인증을 먼저 완료해 주세요. 인증 메일 재전송을 사용할 수 있습니다.');
    session = {uid:result.localId, token:result.idToken, refresh:result.refreshToken, expires:Date.now()+Number(result.expiresIn)*1000};
  }

  async function verification(email,password,create) {
    const result = await auth(create?'signUp':'signInWithPassword', {email,password,returnSecureToken:true});
    await auth('sendOobCode',{requestType:'VERIFY_EMAIL',idToken:result.idToken});
  }

  async function access() {
    if (!session) throw Error('먼저 클라우드 계정에 로그인해 주세요.');
    if (session.expires <= Date.now()+60000) {
      const refreshed = await api(`https://securetoken.googleapis.com/v1/token?key=${key}`,{
        method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
        body:new URLSearchParams({grant_type:'refresh_token',refresh_token:session.refresh})
      });
      if (refreshed.user_id !== session.uid) throw Error('다시 로그인해 주세요.');
      session.token=refreshed.id_token; session.refresh=refreshed.refresh_token;
      session.expires=Date.now()+Number(refreshed.expires_in)*1000;
    }
    return session;
  }

  async function pathFor(studentId) {
    if (!/^[A-Za-z0-9_-]{1,40}$/.test(studentId)) throw Error('학번은 영문, 숫자, 하이픈, 밑줄로 입력해 주세요.');
    const {uid,token} = await access();
    return {url:`${db}/counselUsers/${enc(uid)}/students/${enc(studentId)}/entries`,headers:{Authorization:`Bearer ${token}`}};
  }

  async function list(studentId) {
    const {url,headers} = await pathFor(studentId);
    let pageToken=''; const entries=[];
    do {
      const q=new URLSearchParams({pageSize:'100',orderBy:'savedAt desc'});
      if(pageToken) q.set('pageToken',pageToken);
      const data=await api(`${url}?${q}`,{headers});
      for(const {fields} of (data.documents||[])) {
        const question=fields?.question?.stringValue, answer=fields?.answer?.stringValue;
        if(typeof question==='string' && typeof answer==='string') entries.push({question,answer});
      }
      pageToken=data.nextPageToken||'';
    } while(pageToken);
    return entries.reverse();
  }

  async function write(studentId, entry, entryId) {
    const {url,headers} = await pathFor(studentId);
    const fields={question:{stringValue:entry.question},answer:{stringValue:entry.answer},
      savedAt:{timestampValue:new Date(entry.timestamp*1000).toISOString()}};
    await api(`${url}/${enc(entryId)}`,{method:'PATCH',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({fields})});
  }

  return {configured, get signedIn(){return Boolean(session)}, signIn, verification, list, write, signOut(){session=null}};
}

const counselCloud = makeCounselCloud(COUNSEL_FIREBASE);

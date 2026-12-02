(function(){
  var form=document.getElementById('idvScanForm'); if(!form) return;
  var panels=[1,2,3,4,5].map(function(n){return document.getElementById('idv-panel-'+n);});
  var steps=[].slice.call(document.querySelectorAll('.idv-step'));
  var status=document.getElementById('idvStatus');
  var video=document.getElementById('idvVideo'), placeholder=document.getElementById('idvPlaceholder');
  var startBtn=document.getElementById('idvStart'), retakeBtn=document.getElementById('idvRetake');
  var verifyBtn=document.getElementById('idvVerify');
  var guide=document.getElementById('idvGuide'), hint=document.getElementById('idvGuideHint');
  var cameraSelect=document.getElementById('idvCamera'), CAMERA_KEY='pawtrack-camera-id';
  var POSES=['Look straight at the camera.','Look to the left.','Look to the right.','Move closer to the camera.','Move slightly farther away.'];
  var instr=[].slice.call(document.querySelectorAll('.idv-instructions li'));
  var FRAMES=POSES.length, POSE_POLL_MS=350, POSE_TIMEOUT_MS=20000, START_DELAY_MS=600, TIMEOUT_MS=120000;
  var baselineSpan=0;
  var blobs=[], stream=null, busy=false, startTimer=null, timeoutTimer=null, timedOut=false;

  function setStatus(m,k){status.textContent=m||'';status.className='face-status'+(k?' '+k:'');}
  function setGuide(state,text){if(guide)guide.className='face-guide '+state;if(hint)hint.textContent=text||'';}
  function show(n){panels.forEach(function(p,i){p.hidden=(i+1)!==n;});steps.forEach(function(s,i){s.classList.toggle('active',i+1===n);s.classList.toggle('done',i+1<n);});}
  function wait(ms){return new Promise(function(resolve){setTimeout(resolve,ms);});}

  function cameraError(error){
    if(!error)return 'Could not open the camera.';
    if(error.name==='NotAllowedError'||error.name==='SecurityError')return 'Camera permission was denied. Allow camera access and press Start camera.';
    if(error.name==='NotFoundError')return 'No camera was found on this device.';
    if(error.name==='NotReadableError')return 'The camera is already in use by another app.';
    return error.message||'Could not open the camera.';
  }

  function capture(){
    return new Promise(function(resolve,reject){
      var w=video.videoWidth||0,h=video.videoHeight||0;
      if(!w||!h){reject(new Error('The camera is not ready yet.'));return;}
      var c=document.createElement('canvas');c.width=w;c.height=h;
      var ctx=c.getContext('2d');
      ctx.translate(w,0);ctx.scale(-1,1);ctx.drawImage(video,0,0,w,h);
      c.toBlob(function(b){b?resolve(b):reject(new Error('Could not capture the camera image.'));},'image/jpeg',0.9);
    });
  }

  form.addEventListener('submit',async function(e){
    e.preventDefault();
    if(!document.getElementById('idv_consent').checked){setStatus('Please consent to ID and facial data processing.','error');return;}
    setStatus('Scanning ID...','');
    try{
      var res=await fetch(PAW_SETTINGS_URLS.scan,{method:'POST',body:new FormData(form),headers:{'Accept':'application/json'}});
      var d=await res.json();
      if(!res.ok||!d.ok){setStatus(d.error||'ID scan failed.','error');return;}
      var f=d.fields||{};
      document.getElementById('idvFields').innerHTML=['full_name','date_of_birth','id_number','address','expiry_date'].map(function(k){
        return '<div style="grid-column:'+(k==='address'?'1/-1':'auto')+'"><span>'+k.replace('_',' ')+'</span>'+String(f[k]||'-')+'</div>';
      }).join('');
      setStatus('ID scanned successfully.','ok');show(2);
    }catch(err){setStatus(err.message||'Scan failed','error');}
  });

  document.getElementById('idvToFace').addEventListener('click',function(){show(3);startCam();});

  function clearTimers(){if(startTimer){clearTimeout(startTimer);startTimer=null;}if(timeoutTimer){clearTimeout(timeoutTimer);timeoutTimer=null;}}

  function savedCamera(){try{return localStorage.getItem(CAMERA_KEY)||'';}catch(e){return '';}}
  function selectedCamera(){return (cameraSelect&&cameraSelect.value)||savedCamera();}

  async function refreshCameras(){
    if(!cameraSelect||!navigator.mediaDevices||!navigator.mediaDevices.enumerateDevices)return;
    try{
      var devices=await navigator.mediaDevices.enumerateDevices();
      var current=selectedCamera();
      cameraSelect.innerHTML='<option value="">Default camera</option>';
      devices.filter(function(d){return d.kind==='videoinput';}).forEach(function(d,i){
        var opt=document.createElement('option');opt.value=d.deviceId;
        opt.textContent=d.label||('Camera '+(i+1));cameraSelect.appendChild(opt);
      });
      if(current)cameraSelect.value=current;
    }catch(e){}
  }
  refreshCameras();

  function scheduleAuto(){
    clearTimers();timedOut=false;
    startTimer=setTimeout(runAuto,START_DELAY_MS);
    timeoutTimer=setTimeout(function(){
      if(!busy&&!blobs.length){
        timedOut=true;
        setStatus('Face detection timed out. Center your face and press Retake.','error');
        setGuide('searching','Face not detected');
        if(retakeBtn)retakeBtn.hidden=false;
      }
    },TIMEOUT_MS);
  }

  async function startCam(){
    if(stream)return;
    setStatus('Starting camera...','');
    try{
      var id=selectedCamera();
      var constraints=id?{deviceId:{exact:id},width:{ideal:640},height:{ideal:480}}:{facingMode:'user',width:{ideal:640},height:{ideal:480}};
      stream=await navigator.mediaDevices.getUserMedia({video:constraints,audio:false});
      await refreshCameras();
      video.srcObject=stream;await video.play();video.classList.add('live');
      if(placeholder)placeholder.hidden=true;
      startBtn.textContent='Stop camera';
      setStatus('Camera ready. Hold still — capture starts automatically.','ok');
      setGuide('searching','Center your face in the circle');
      scheduleAuto();
    }catch(err){setStatus(cameraError(err),'error');}
  }

  function stopCam(){
    clearTimers();
    if(stream)stream.getTracks().forEach(function(t){t.stop();});
    stream=null;video.srcObject=null;video.classList.remove('live');
    if(placeholder)placeholder.hidden=false;
    startBtn.textContent='Start camera';
    if(verifyBtn)verifyBtn.disabled=true;
    setGuide('searching','Center your face in the circle');
  }

  function matchesPose(i,d){
    if(i===0)return Math.abs(d.yaw)<=0.10;
    if(i===1)return d.yaw<=-0.16;
    if(i===2)return d.yaw>=0.16;
    if(i===3)return baselineSpan>0 && d.span>=baselineSpan*1.22;
    if(i===4)return baselineSpan>0 && d.span<=baselineSpan*0.82;
    return false;
  }

  function poseHint(i,d){
    if(i===0)return Math.abs(d.yaw)<=0.10?'Front detected':'Turn to face the camera';
    if(i===1)return d.yaw<=-0.16?'Left detected':'Turn your head to the left';
    if(i===2)return d.yaw>=0.16?'Right detected':'Turn your head to the right';
    if(i===3)return (baselineSpan>0 && d.span>=baselineSpan*1.22)?'Closer detected':'Move closer to the camera';
    if(i===4)return (baselineSpan>0 && d.span<=baselineSpan*0.82)?'Farther detected':'Move farther from the camera';
    return POSES[i];
  }

  async function readPose(){
    var blob=await capture();
    var fd=new FormData();
    var csrf=document.getElementById('pawCsrf');
    if(csrf)fd.append('csrf_token',csrf.value);
    fd.append('face_image',blob,'pose.jpg');
    var res=await fetch(PAW_SETTINGS_URLS.pose,{method:'POST',body:fd,headers:{'Accept':'application/json'}});
    var d=await res.json();
    if(!res.ok||!d.ok)throw new Error(d.error||'Pose detection failed.');
    return {blob:blob,data:d};
  }

  async function waitForPose(i){
    var deadline=Date.now()+POSE_TIMEOUT_MS;
    while(Date.now()<deadline){
      try{
        var r=await readPose();
        if(i===0 && !baselineSpan && Math.abs(r.data.yaw)<=0.10)baselineSpan=r.data.span;
        setGuide('ready',poseHint(i,r.data));
        if(matchesPose(i,r.data)){
          setGuide('captured',POSES[i]+' detected');
          return r.blob;
        }
      }catch(err){setGuide('searching',err.message||'Face not visible');}
      await wait(POSE_POLL_MS);
    }
    throw new Error('Could not detect "'+POSES[i]+'" in time. Press Retake and try again.');
  }

  async function runAuto(){
    if(busy||!stream||timedOut)return;
    busy=true;blobs=[];
    setStatus('Hold still — follow the highlighted pose...','');
    try{
      baselineSpan=0;
      for(var i=0;i<FRAMES;i++){
        if(!stream)return;
        instr.forEach(function(li,n){li.classList.toggle('active',n===i);li.classList.toggle('done',n<i);});
        setGuide('ready',POSES[i]);
        setStatus('Waiting for: '+POSES[i],'');
        blobs.push(await waitForPose(i));
        await wait(250);
      }
      instr.forEach(function(li){li.classList.remove('active');li.classList.add('done');});
      setGuide('captured','All five poses detected');
      setStatus('All five poses detected. Press Verify face to finish.','ok');
      if(verifyBtn)verifyBtn.disabled=false;
    }catch(err){
      setStatus(err.message||'Capture failed','error');
      setGuide('searching','Center your face in the circle');
      if(retakeBtn)retakeBtn.hidden=false;
    }finally{busy=false;}
  }

  async function verify(){
    show(4);setStatus('Comparing your face with the ID photo...','');
    try{
      var fd=new FormData();
      var csrf=document.getElementById('pawCsrf');
      if(csrf)fd.append('csrf_token',csrf.value);
      blobs.forEach(function(b,i){fd.append('face_image',b,'frame'+(i+1)+'.jpg');});
      var res=await fetch(PAW_SETTINGS_URLS.face,{method:'POST',body:fd,headers:{'Accept':'application/json'}});
      var d=await res.json();
      if(!res.ok||!d.ok){
        show(3);setStatus(d.error||'Face did not match. Center your face and press Retake.','error');
        setGuide('searching','Center your face in the circle');
        if(verifyBtn)verifyBtn.disabled=true;
        if(retakeBtn)retakeBtn.hidden=false;
        return;
      }
      document.getElementById('idvResultTitle').textContent='Verification successful';
      document.getElementById('idvResultMsg').textContent=d.message+' Match score: '+d.score;
      var st=document.getElementById('idv-status');
      if(st)st.innerHTML='Status: <b style="color:var(--ok)">verified</b> just now';
      setStatus('','ok');show(5);stopCam();
      setTimeout(function(){window.location.reload();},2500);
    }catch(err){setStatus(err.message||'Error','error');if(retakeBtn)retakeBtn.hidden=false;}
  }

  startBtn.addEventListener('click',function(){if(stream)stopCam();else startCam();});
  if(cameraSelect)cameraSelect.addEventListener('change',function(){
    try{localStorage.setItem(CAMERA_KEY,cameraSelect.value);}catch(e){}
    if(stream)stopCam();
    startCam();
  });
  if(verifyBtn)verifyBtn.addEventListener('click',function(){
    if(!verifyBtn.disabled && blobs.length===FRAMES) verify();
  });
  if(retakeBtn)retakeBtn.addEventListener('click',function(){
    blobs=[];timedOut=false;baselineSpan=0;retakeBtn.hidden=true;
    if(verifyBtn)verifyBtn.disabled=true;
    instr.forEach(function(li){li.classList.remove('active','done');});
    setGuide('searching','Center your face in the circle');
    setStatus('Retaking captures...','');
    if(stream)scheduleAuto();else startCam();
  });
  document.getElementById('idvAgain').addEventListener('click',function(){window.location.reload();});
})();

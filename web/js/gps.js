// GPS 定位与逆地理编码

// 页面加载后自动定位
function autoGetGPS() {
    if (!navigator.geolocation) return;
    if (window._cachedGPS) return;
    navigator.geolocation.getCurrentPosition(
        async (position) => {
            window._cachedGPS = {
                lat: position.coords.latitude,
                lng: position.coords.longitude
            };

            try {
                const locResp = await fetch(`${API_BASE}/location?lat=${window._cachedGPS.lat}&lng=${window._cachedGPS.lng}`);
                const locData = await locResp.json();

                if (locData.status === 'success') {
                    window._cachedAddress = {
                        province: locData.province || '',
                        city: locData.city || '',
                        district: locData.district || '',
                        street: locData.street || '',
                        fullAddress: locData.full_address || ''
                    };
                    console.log(`📍 已自动获取位置:`, window._cachedAddress);

                    const gpsBtn = document.getElementById('gpsBtn');
                    if (gpsBtn) {
                        gpsBtn.innerHTML = `<span>📍</span> ${window._cachedAddress.city || '已定位'}`;
                        setTimeout(() => { 
                            gpsBtn.innerHTML = '<span>📍</span> 定位'; 
                        }, 3000);
                    }
                }
            } catch (err) {
                console.warn('逆地理编码失败:', err);
            }
        },
        (err) => {
            console.warn('GPS定位失败:', err.message);
        }
    );
}

function getGPSLocation() {
    const gpsBtn = document.getElementById('gpsBtn');
    gpsBtn.disabled = true;
    gpsBtn.innerHTML = '<span>⏳</span> 定位中...';

    if (!navigator.geolocation) {
        showError('当前浏览器不支持GPS定位');
        gpsBtn.disabled = false;
        gpsBtn.innerHTML = '<span>📍</span> 定位';
        return;
    }

    navigator.geolocation.getCurrentPosition(
        async (position) => {
            const lat = position.coords.latitude;
            const lng = position.coords.longitude;
            const accuracy = position.coords.accuracy;

            window._cachedGPS = { lat, lng };

            try {
                const resp = await fetch(`${API_BASE}/location?lat=${lat}&lng=${lng}`);
                const data = await resp.json();
                if (data.status === 'success' && data.city) {
                    const msg = `从我的位置到`;
                    messageInput.value = msg;
                    messageInput.focus();
                    messageInput.setSelectionRange(msg.length, msg.length);

                    console.log("📍 GPS 定位成功：", data.city);
                } else {
                    console.log("📍 GPS 坐标：", lat, lng);
                }
            } catch (e) {
                console.log("📍 GPS 定位异常", e);
            }

            updateCharCount();
            updateSendBtnState();
            gpsBtn.disabled = false;
            gpsBtn.innerHTML = '<span>📍</span> 已定位';
            setTimeout(() => { gpsBtn.innerHTML = '<span>📍</span> 定位'; }, 3000);
        },
        (error) => {
            let msg = '定位失败';
            switch (error.code) {
                case error.PERMISSION_DENIED: msg = '用户拒绝了定位权限'; break;
                case error.POSITION_UNAVAILABLE: msg = '位置信息不可用'; break;
                case error.TIMEOUT: msg = '定位请求超时'; break;
                default: msg = error.message;
            }
            showError(`GPS定位失败: ${msg}`);
            gpsBtn.disabled = false;
            gpsBtn.innerHTML = '<span>📍</span> 定位';
        },
        {
            enableHighAccuracy: true,
            timeout: 10000,
            maximumAge: 0
        }
    );
}

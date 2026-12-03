import axios from 'axios'
const ElLoading = { service: () => ({ close: () => {} }) }
import {getCookie} from "./array";
import notify from "./notify";

axios.defaults.baseURL = process.env.VUE_APP_BASE_URL
axios.defaults.withCredentials = true
axios.defaults.headers.post['Content-Type'] = 'application/json'
const loadingToast = [];

function normalizeMessage(value) {
    if (typeof value === 'string') {
        return value;
    }
    if (Array.isArray(value)) {
        return value.map(normalizeMessage).filter(Boolean).join('; ');
    }
    if (value && typeof value === 'object') {
        const detail = normalizeMessage(value.detail);
        if (detail) {
            return detail;
        }
        const message = normalizeMessage(value.message);
        if (message) {
            return message;
        }
        return Object.entries(value)
            .filter(([key]) => key !== 'detail' && key !== 'message')
            .map(([key, nestedValue]) => {
                const nestedMessage = normalizeMessage(nestedValue);
                return nestedMessage ? `${key}: ${nestedMessage}` : '';
            })
            .filter(Boolean)
            .join('; ');
    }
    return '';
}

function responseMessage(data, fallback) {
    return normalizeMessage(data) || fallback;
}

axios.interceptors.request.use(
    (config)=>{
    loadingToast.push(ElLoading.service({
      lock: true,
      text: "Loading...",
      background: "rgba(0, 0, 0, 0.2)",
    }));
        let csrftoken = getCookie('csrftoken')
        if(csrftoken){
            config.headers['X-CSRFToken'] = csrftoken;
        }
        return config
    }
)

axios.interceptors.response.use(
    response => {
      if (loadingToast.length > 0) {
        loadingToast.pop().close();
      }
      return response;
    },
    error => {
      if (loadingToast.length > 0) {
        loadingToast.pop().close();
      }
      if (error && error.response && error.response.status) {
        const data = error.response.data;
        switch (error.response.status) {
          case 401:
            window.location.replace("/user/login/");
            break;
          case 403: {
            const detail = data && typeof data === 'object' && !Array.isArray(data)
              ? data.detail
              : undefined;
            if (typeof detail === 'string' && detail.includes('Authentication credentials were not provided.')) {
              window.location.replace("/user/login/");
            } else {
              notify.error(responseMessage(data, 'Permission denied.'));
            }
            break;
          }
          case 404:
            notify.error(responseMessage(data, 'The request does not exist.'));
            break;
          case 400:
            notify.error(responseMessage(data, 'The request parameter error'));
            break;
          default:
            notify.error(responseMessage(data, 'Request failed.'));
        }
      }
      return Promise.reject(error);
    }
);

export default axios

import axios from "../utils/axios";

export function getAccessTokenList() {
    return axios.get(`/user/tokens/`)
}

export function dealAccessTokenList(obj) {
    return obj.data.results.map(item => {
        return {
            id: item.id,
            application: item.application,
            expires: item.expires,
            scope: item.scope,
            created: item.created,
            updated: item.updated
        }
    })
}

export function deleteAccessToken(id) {
    return axios.delete(`/user/tokens/` + id)
}
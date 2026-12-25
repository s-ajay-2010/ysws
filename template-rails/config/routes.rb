# The /api/v1 contract the starter site and the Django backend share.
# Trailing slashes (projects/, projects/1/) route the same as without.
Rails.application.routes.draw do
  get "healthz", to: proc { [200, { "content-type" => "text/plain" }, ["ok"]] }

  root to: redirect("/app/")
  get "app", to: "site#index"
  get "app/*path", to: "site#index", format: false
  get "static/site/:file", to: "site#asset", constraints: { file: %r{[A-Za-z0-9_.-]+} }, format: false

  scope "api/v1", module: "api/v1", as: "api", defaults: { format: :json } do
    get "session", to: "sessions#show"

    get "auth/login", to: "auth#login"
    get "auth/callback", to: "auth#callback"
    post "auth/logout", to: "auth#logout"

    get "me", to: "users#me"
    patch "me", to: "users#update_me"
    get "users", to: "users#index"
    get "users/:id", to: "users#show"
    post "users/:id/role", to: "users#role"
    post "users/:id/ban", to: "users#ban"
    post "users/:id/unban", to: "users#unban"

    resources :projects, only: %i[index show create update destroy] do
      member do
        put :hackatime
        post :check
        post :ship
      end
    end

    get "hackatime/projects", to: "hackatime#projects"
    get "hackatime/connect", to: "hackatime#connect"
    get "hackatime/callback", to: "hackatime#callback"
    get "hackatime/account", to: "hackatime#account"
    post "hackatime/disconnect", to: "hackatime#disconnect"

    get "ledger/balance", to: "ledger#balance"
    resources :ledger, only: %i[index show], controller: "ledger"

    scope "shop" do
      resources :items, only: %i[index show], controller: "shop_items", as: "shop_items"
      resources :orders, only: %i[index show create], controller: "orders" do
        member do
          post :cancel
          post :fulfill
          post :refund
        end
      end
    end

    post "webhooks/ari", to: "webhooks#ari"
  end
end

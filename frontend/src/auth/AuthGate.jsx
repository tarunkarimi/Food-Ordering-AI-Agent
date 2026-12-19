import {
  cloneElement,
  useEffect,
  useMemo,
  useState,
} from "react";
import { Eye, EyeOff, Utensils } from "lucide-react";

import {
  apiRequest,
  clearAuth,
  getAccessToken,
  getStoredUser,
  saveAuth,
  saveUser,
} from "./auth";

import "./AuthGate.css";

const MODES = {
  LOGIN: "login",
  SIGNUP: "signup",
  VERIFY_SIGNUP: "verify-signup",
  LOGIN_OTP: "login-otp",
  FORGOT_PASSWORD: "forgot-password",
};

function getIdentityField(mode, identity) {
  if (identity === "phone") {
    return {
      name: "phone",
      label: "Phone number",
      type: "tel",
      placeholder: "+91 9876543210",
    };
  }

  return {
    name: "email",
    label: "Email address",
    type: "email",
    placeholder: "you@example.com",
  };
}

function getErrorMessage(data, fallback) {
  if (typeof data?.detail === "string") {
    return data.detail;
  }

  if (Array.isArray(data?.detail)) {
    return data.detail
      .map((item) => item?.msg)
      .filter(Boolean)
      .join(", ");
  }

  return fallback;
}

async function readResponseData(response) {
  const text = await response.text();

  if (!text || response.status >= 500) {
    return {};
  }

  try {
    return JSON.parse(text);
  } catch {
    return {};
  }
}
function AuthForm({
  mode,
  identity,
  setIdentity,
  onLogin,
  onSignup,
  onRequestLoginOtp,
  onForgotPassword,
  loading,
  error,
}) {
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const identityField = useMemo(
    () => getIdentityField(mode, identity),
    [mode, identity]
  );

  const isSignup = mode === MODES.SIGNUP;
  const isLogin = mode === MODES.LOGIN;

  function submit(event) {
    event.preventDefault();

    const value =
      identity === "email"
        ? email.trim()
        : phone.trim();

    if (!value) {
      return;
    }

    if (isSignup) {
      onSignup({
        email:
          identity === "email"
            ? value
            : undefined,
        phone:
          identity === "phone"
            ? value
            : undefined,
        password,
      });

      return;
    }

    onLogin({
      email:
        identity === "email"
          ? value
          : undefined,
      phone:
        identity === "phone"
          ? value
          : undefined,
      password,
    });
  }

  return (
    <form
      className="auth-form"
      onSubmit={submit}
    >
      <div className="identity-switch">
        <button
          type="button"
          className={
            identity === "email"
              ? "active"
              : ""
          }
          onClick={() => setIdentity("email")}
          disabled={loading}
        >
          Email
        </button>

        <button
          type="button"
          className={
            identity === "phone"
              ? "active"
              : ""
          }
          onClick={() => setIdentity("phone")}
          disabled={loading}
        >
          Phone
        </button>
      </div>

      <label>
        <span>{identityField.label}</span>

        <input
          type={identityField.type}
          value={
            identity === "email"
              ? email
              : phone
          }
          onChange={(event) =>
            identity === "email"
              ? setEmail(event.target.value)
              : setPhone(event.target.value)
          }
          placeholder={
            identityField.placeholder
          }
          autoComplete={
            identity === "email"
              ? "email"
              : "tel"
          }
          disabled={loading}
          required
        />
      </label>

      <div className="auth-field">
        <label htmlFor="auth-password">Password</label>
        <div className="password-input-wrap">
          <input
          id="auth-password"
          type={showPassword ? "text" : "password"}
          value={password}
          onChange={(event) =>
            setPassword(event.target.value)
          }
          placeholder="Minimum 8 characters"
          autoComplete={
            isSignup
              ? "new-password"
              : "current-password"
          }
          minLength={8}
          disabled={loading}
          required
          />
          <button
            type="button"
            className="password-visibility"
            onClick={() => setShowPassword((visible) => !visible)}
            aria-label={showPassword ? "Hide password" : "Show password"}
            aria-pressed={showPassword}
          >
            {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
          </button>
        </div>
      </div>

      {error && (
        <div className="auth-error">
          {error}
        </div>
      )}

      <button
        className="auth-primary-button"
        type="submit"
        disabled={
          loading ||
          !password ||
          (identity === "email"
            ? !email.trim()
            : !phone.trim())
        }
      >
        {loading
          ? "Please wait..."
          : isSignup
          ? "Create Account"
          : "Sign In"}
      </button>

      {isLogin && (
        <button
          type="button"
          className="auth-link-button"
          onClick={onForgotPassword}
          disabled={loading}
        >
          Forgot password?
        </button>
      )}

      {isLogin && (
        <button
          type="button"
          className="auth-secondary-button"
          disabled={loading}
          onClick={() => {
            const value =
              identity === "email"
                ? email.trim()
                : phone.trim();

            onRequestLoginOtp({
              email:
                identity === "email"
                  ? value
                  : undefined,
              phone:
                identity === "phone"
                  ? value
                  : undefined,
            });
          }}
        >
          Sign in with OTP
        </button>
      )}
    </form>
  );
}

function ForgotPasswordForm({ identity, setIdentity, onRequest, onVerify, onComplete, onBack, loading, error }) {
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [sent, setSent] = useState(false);
  const [verified, setVerified] = useState(false);

  const value =
    identity === "email"
      ? email.trim()
      : phone.trim();

  async function requestCode() {
    if (!value) {
      return;
    }

    const ok = await onRequest({
      email:
        identity === "email"
          ? value
          : undefined,
      phone:
        identity === "phone"
          ? value
          : undefined,
    });

    if (ok) {
      setCode("");
      setPassword("");
      setConfirmPassword("");
      setVerified(false);
      setSent(true);
    }
  }

  async function verifyCode() {
    if (!/^\d{6}$/.test(code)) {
      return;
    }

    const ok = await onVerify(code);

    if (ok) {
      setVerified(true);
    }
  }

  async function submitPassword() {
    if (
      password.length < 12 ||
      password !== confirmPassword
    ) {
      return;
    }

    await onComplete({
      code,
      new_password: password,
    });
  }

  return (
    <div className="auth-form">
      <div className="auth-heading">
        <h2>
          {!sent
            ? "Forgot your password?"
            : !verified
            ? "Verify your OTP"
            : "Create a new password"}
        </h2>

        <p>
          {!sent
            ? "Choose where you want to receive your one-time code."
            : !verified
            ? "Enter the 6-digit code sent to your email or phone."
            : "Your OTP has been verified. Choose a new password."}
        </p>
      </div>

      {!sent ? (
        <>
          <div className="identity-switch">
            <button
              type="button"
              className={
                identity === "email"
                  ? "active"
                  : ""
              }
              onClick={() =>
                setIdentity("email")
              }
              disabled={loading}
            >
              Email
            </button>

            <button
              type="button"
              className={
                identity === "phone"
                  ? "active"
                  : ""
              }
              onClick={() =>
                setIdentity("phone")
              }
              disabled={loading}
            >
              Phone
            </button>
          </div>

          <label>
            <span>
              {identity === "email"
                ? "Email address"
                : "Phone number"}
            </span>

            <input
              type={
                identity === "email"
                  ? "email"
                  : "tel"
              }
              value={value}
              onChange={(event) =>
                identity === "email"
                  ? setEmail(event.target.value)
                  : setPhone(event.target.value)
              }
              placeholder={
                identity === "email"
                  ? "you@example.com"
                  : "+91 9876543210"
              }
              disabled={loading}
              autoComplete={
                identity === "email"
                  ? "email"
                  : "tel"
              }
            />
          </label>

          {error && (
            <div className="auth-error">
              {error}
            </div>
          )}

          <button
            className="auth-primary-button"
            type="button"
            onClick={requestCode}
            disabled={loading || !value}
          >
            {loading
              ? "Sending..."
              : "Send OTP"}
          </button>
        </>
      ) : !verified ? (
        <>
          <label>
            <span>6-digit OTP</span>

            <input
              inputMode="numeric"
              maxLength={6}
              value={code}
              onChange={(event) =>
                setCode(
                  event.target.value.replace(
                    /\D/g,
                    ""
                  )
                )
              }
              placeholder="123456"
              disabled={loading}
              autoComplete="one-time-code"
            />
          </label>

          {error && (
            <div className="auth-error">
              {error}
            </div>
          )}

          <button
            className="auth-primary-button"
            type="button"
            onClick={verifyCode}
            disabled={
              loading ||
              code.length !== 6
            }
          >
            {loading
              ? "Verifying..."
              : "Verify OTP"}
          </button>

          <button
            type="button"
            className="auth-secondary-button"
            onClick={requestCode}
            disabled={loading}
          >
            Resend OTP
          </button>
        </>
      ) : (
        <>
          <label>
            <span>New password</span>

            <input
              type="password"
              value={password}
              onChange={(event) =>
                setPassword(
                  event.target.value
                )
              }
              placeholder="Minimum 12 characters"
              disabled={loading}
              autoComplete="new-password"
            />
          </label>

          <label>
            <span>
              Confirm new password
            </span>

            <input
              type="password"
              value={confirmPassword}
              onChange={(event) =>
                setConfirmPassword(
                  event.target.value
                )
              }
              placeholder="Re-enter your password"
              disabled={loading}
              autoComplete="new-password"
            />
          </label>

          {error && (
            <div className="auth-error">
              {error}
            </div>
          )}

          <button
            className="auth-primary-button"
            type="button"
            onClick={submitPassword}
            disabled={
              loading ||
              password.length < 12 ||
              password !== confirmPassword
            }
          >
            {loading
              ? "Resetting..."
              : "Reset Password"}
          </button>
        </>
      )}

      <button
        type="button"
        className="auth-link-button"
        onClick={onBack}
        disabled={loading}
      >
        Back to Sign In
      </button>
    </div>
  );
}

export default function AuthGate({
  children,
}) {
  const [mode, setMode] = useState(
    MODES.LOGIN
  );

  const [identity, setIdentity] =
    useState("email");

  const [user, setUser] = useState(
    getStoredUser
  );

  const [loading, setLoading] =
    useState(Boolean(getAccessToken()));

  const [error, setError] =
    useState("");

  const [verificationUser, setVerificationUser] =
    useState(null);

  const [verificationCode, setVerificationCode] =
    useState("");

  const [loginOtpIdentity, setLoginOtpIdentity] =
    useState(null);

  const [loginOtpCode, setLoginOtpCode] =
    useState("");

  const [forgotIdentity, setForgotIdentity] = useState(null);

  const [checkingSession, setCheckingSession] =
    useState(Boolean(getAccessToken()));

  useEffect(() => {
    function handleAuthExpired() {
      setUser(null);
      setError(
        "Your session has expired. Please sign in again."
      );
      setMode(MODES.LOGIN);
      setVerificationUser(null);
      setVerificationCode("");
      setLoginOtpIdentity(null);
      setLoginOtpCode("");
      setForgotIdentity(null);
    }

    window.addEventListener(
      "food-agent-auth-expired",
      handleAuthExpired
    );

    return () => {
      window.removeEventListener(
        "food-agent-auth-expired",
        handleAuthExpired
      );
    };
  }, []);

  useEffect(() => {
    let active = true;

    async function restoreSession() {
      const token = getAccessToken();

      if (!token) {
        if (active) {
          setCheckingSession(false);
          setLoading(false);
        }

        return;
      }

      try {
        const response = await apiRequest(
          "/api/auth/me"
        );

        if (!response.ok) {
          throw new Error(
            "Authentication session is no longer valid."
          );
        }

        const authenticatedUser =
          await response.json();

        if (active) {
          saveUser(authenticatedUser);
          setUser(authenticatedUser);
        }
      } catch {
        clearAuth();

        if (active) {
          setUser(null);
        }
      } finally {
        if (active) {
          setCheckingSession(false);
          setLoading(false);
        }
      }
    }

    restoreSession();

    return () => {
      active = false;
    };
  }, []);

  async function handleSignup(payload) {
    setError("");
    setLoading(true);

    try {
      const response = await apiRequest(
        "/api/auth/signup",
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );

      const data = await readResponseData(response);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            data,
            "Unable to create your account."
          )
        );
      }

      const channel = payload.email
        ? "email"
        : "phone";

      setVerificationUser({
        ...data,
        channel,
      });

      setVerificationCode("");
      setMode(MODES.VERIFY_SIGNUP);
    } catch (requestError) {
      setError(
        requestError?.message ||
          "Unable to create your account."
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleSignupVerification() {
    if (
      !verificationUser ||
      !/^\d{6}$/.test(
        verificationCode.trim()
      )
    ) {
      setError(
        "Enter the 6-digit verification code."
      );
      return;
    }

    setError("");
    setLoading(true);

    try {
      const response = await apiRequest(
        "/api/auth/verification/verify",
        {
          method: "POST",
          body: JSON.stringify({
            user_id: verificationUser.id,
            channel:
              verificationUser.channel,
            purpose: "signup",
            code: verificationCode.trim(),
          }),
        }
      );

      const data = await readResponseData(response);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            data,
            "Verification failed."
          )
        );
      }

      setVerificationUser(null);
      setVerificationCode("");
      setMode(MODES.LOGIN);
      setError(
        "Verification successful. You can now sign in."
      );
    } catch (requestError) {
      setError(
        requestError?.message ||
          "Verification failed."
      );
    } finally {
      setLoading(false);
    }
  }

  async function resendSignupVerification() {
    if (!verificationUser) {
      return;
    }

    setError("");
    setLoading(true);

    try {
      const response = await apiRequest(
        "/api/auth/verification/request",
        {
          method: "POST",
          body: JSON.stringify({
            user_id: verificationUser.id,
            channel:
              verificationUser.channel,
            purpose: "signup",
          }),
        }
      );

      const data = await readResponseData(response);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            data,
            "Unable to resend verification code."
          )
        );
      }

      setError(
        "A new verification code has been requested."
      );
    } catch (requestError) {
      setError(
        requestError?.message ||
          "Unable to resend verification code."
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleLogin(payload) {
    setError("");
    setLoading(true);

    try {
      const response = await apiRequest(
        "/api/auth/login",
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );

      const data = await readResponseData(response);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            data,
            "Unable to sign in."
          )
        );
      }

      saveAuth(data);
      setUser(data.user);
      setError("");
    } catch (requestError) {
      setError(
        requestError?.message ||
          "Unable to sign in."
      );
    } finally {
      setLoading(false);
    }
  }

  async function requestLoginOtp(payload) {
    setError("");

    if (
      !payload.email &&
      !payload.phone
    ) {
      setError(
        "Enter your email or phone number first."
      );
      return;
    }

    setLoading(true);

    try {
      const response = await apiRequest(
        "/api/auth/login/otp/request",
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );

      const data = await readResponseData(response);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            data,
            "Unable to start OTP login."
          )
        );
      }

      setLoginOtpIdentity(payload);
      setLoginOtpCode("");
      setMode(MODES.LOGIN_OTP);
    } catch (requestError) {
      setError(
        requestError?.message ||
          "Unable to start OTP login."
      );
    } finally {
      setLoading(false);
    }
  }

  async function verifyLoginOtp() {
    if (
      !loginOtpIdentity ||
      !/^\d{6}$/.test(
        loginOtpCode.trim()
      )
    ) {
      setError(
        "Enter the 6-digit OTP."
      );
      return;
    }

    setError("");
    setLoading(true);

    try {
      const response = await apiRequest(
        "/api/auth/login/otp/verify",
        {
          method: "POST",
          body: JSON.stringify({
            ...loginOtpIdentity,
            code: loginOtpCode.trim(),
          }),
        }
      );

      const data = await readResponseData(response);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            data,
            "OTP verification failed."
          )
        );
      }

      saveAuth(data);
      setUser(data.user);
      setLoginOtpIdentity(null);
      setLoginOtpCode("");
      setError("");
    } catch (requestError) {
      setError(
        requestError?.message ||
          "OTP verification failed."
      );
    } finally {
      setLoading(false);
    }
  }

  async function requestPasswordReset(payload) {
    setError("");
    setLoading(true);
    try {
      const response = await apiRequest("/api/auth/password-reset/request", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const data = await readResponseData(response);
      if (!response.ok) throw new Error(getErrorMessage(data, "Unable to request password reset."));
      setForgotIdentity(payload);
      setError("");
      return true;
    } catch (requestError) {
      setError(requestError?.message || "Unable to request password reset.");
      return false;
    } finally {
      setLoading(false);
    }
  }

  async function verifyPasswordReset(code) {
    if (!forgotIdentity) {
      setError("Password reset session is no longer available.");
      return false;
    }

    setError("");
    setLoading(true);

    try {
      const response = await apiRequest(
        "/api/auth/password-reset/verify",
        {
          method: "POST",
          body: JSON.stringify({
            ...forgotIdentity,
            code,
          }),
        }
      );

      const data = await readResponseData(response);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            data,
            "OTP verification failed."
          )
        );
      }

      setError("");
      return true;
    } catch (requestError) {
      setError(
        requestError?.message ||
          "OTP verification failed."
      );
      return false;
    } finally {
      setLoading(false);
    }
  }

  async function completePasswordReset(payload) {
    setError("");
    setLoading(true);
    try {
      const response = await apiRequest("/api/auth/password-reset/complete", {
        method: "POST",
        body: JSON.stringify({ ...forgotIdentity, ...payload }),
      });
      const data = await readResponseData(response);
      if (!response.ok) throw new Error(getErrorMessage(data, "Unable to reset password."));
      setForgotIdentity(null);
      setMode(MODES.LOGIN);
      setError(data.message || "Password reset successful. Please sign in.");
      return true;
    } catch (requestError) {
      setError(requestError?.message || "Unable to reset password.");
      return false;
    } finally {
      setLoading(false);
    }
  }

  async function logout() {
    setLoading(true);

    try {
      const token = getAccessToken();

      if (token) {
        await apiRequest(
          "/api/auth/logout",
          {
            method: "POST",
          }
        );
      }
    } catch (logoutError) {
      console.error(
        "Logout request failed:",
        logoutError
      );
    } finally {
      const browserSessionId = localStorage.getItem("food_agent_session");
      if (browserSessionId) {
        sessionStorage.removeItem(`food_agent_delivery_address:${browserSessionId}`);
        sessionStorage.removeItem(`food_agent_checkout_intent:${browserSessionId}`);
      }
      clearAuth();
      setUser(null);
      setMode(MODES.LOGIN);
      setVerificationUser(null);
      setLoginOtpIdentity(null);
      setForgotIdentity(null);
      setError("");
      setLoading(false);
    }
  }

  if (checkingSession) {
    return (
      <div className="auth-loading-screen">
        <div className="auth-loading-card">
          <div className="auth-logo">FA</div>
          <strong>
            Restoring your session...
          </strong>
          <span>
            Please wait.
          </span>
        </div>
      </div>
    );
  }

  if (user) {
    return (
      <div className="authenticated-app">
        {cloneElement(children, {
          authenticatedUser: user,
          onSignOut: logout,
        })}
      </div>
    );
  }

  return (
    <div className="auth-screen">
      <div className="auth-shell">
        <section className="auth-story" aria-label="FoodAI introduction">
          <div className="auth-story-brand">
            <span className="auth-logo"><Utensils size={20} /></span>
            <span>FoodAI</span>
          </div>
          <div className="auth-story-copy">
            <p className="auth-story-kicker">A BETTER WAY TO FIND YOUR NEXT MEAL</p>
            <h2>Good meals<br /><em>start here.</em></h2>
            <p>Explore the restaurant menu, keep your order close, and get a little help from your food assistant.</p>
          </div>
          <div className="auth-story-caption">
            <span className="auth-caption-dot" />
            <span>Made for the way you like to eat.</span>
          </div>
        </section>

        <div className="auth-card" data-mode={mode}>
        <div className="auth-brand">
          <div className="auth-logo">
            <Utensils size={20} />
          </div>

          <div>
            <h1>FoodAI</h1>
            <p>
              AI-powered food ordering
            </p>
          </div>
        </div>

        {mode === MODES.VERIFY_SIGNUP ? (
          <>
            <div className="auth-heading">
              <h2>
                Verify your account
              </h2>

              <p>
                Enter the 6-digit code sent to
                your{" "}
                {verificationUser?.channel ===
                "email"
                  ? "email address"
                  : "phone number"}
                .
              </p>
            </div>

            <div className="auth-form">
              <label>
                <span>
                  Verification code
                </span>

                <input
                  inputMode="numeric"
                  maxLength={6}
                  value={verificationCode}
                  onChange={(event) =>
                    setVerificationCode(
                      event.target.value
                        .replace(/\D/g, "")
                    )
                  }
                  placeholder="123456"
                  disabled={loading}
                  autoComplete="one-time-code"
                />
              </label>

              {error && (
                <div
                  className={
                    error.includes(
                      "successful"
                    )
                      ? "auth-success"
                      : "auth-error"
                  }
                >
                  {error}
                </div>
              )}

              <button
                className="auth-primary-button"
                type="button"
                onClick={
                  handleSignupVerification
                }
                disabled={
                  loading ||
                  verificationCode.length !==
                    6
                }
              >
                {loading
                  ? "Verifying..."
                  : "Verify Account"}
              </button>

              <button
                type="button"
                className="auth-secondary-button"
                onClick={
                  resendSignupVerification
                }
                disabled={loading}
              >
                Resend Code
              </button>

              <button
                type="button"
                className="auth-link-button"
                onClick={() => {
                  setVerificationUser(
                    null
                  );
                  setVerificationCode("");
                  setError("");
                  setMode(MODES.LOGIN);
                }}
                disabled={loading}
              >
                Back to Sign In
              </button>
            </div>
          </>
        ) : mode === MODES.LOGIN_OTP ? (
          <>
            <div className="auth-heading">
              <h2>
                Sign in with OTP
              </h2>

              <p>
                Enter the 6-digit code sent to
                your{" "}
                {loginOtpIdentity?.email
                  ? "email address"
                  : "phone number"}
                .
              </p>
            </div>

            <div className="auth-form">
              <label>
                <span>
                  One-time password
                </span>

                <input
                  inputMode="numeric"
                  maxLength={6}
                  value={loginOtpCode}
                  onChange={(event) =>
                    setLoginOtpCode(
                      event.target.value
                        .replace(/\D/g, "")
                    )
                  }
                  placeholder="123456"
                  disabled={loading}
                  autoComplete="one-time-code"
                />
              </label>

              {error && (
                <div className="auth-error">
                  {error}
                </div>
              )}

              <button
                className="auth-primary-button"
                type="button"
                onClick={verifyLoginOtp}
                disabled={
                  loading ||
                  loginOtpCode.length !==
                    6
                }
              >
                {loading
                  ? "Verifying..."
                  : "Verify & Sign In"}
              </button>

              <button
                type="button"
                className="auth-link-button"
                onClick={() => {
                  setLoginOtpIdentity(null);
                  setLoginOtpCode("");
                  setError("");
                  setMode(MODES.LOGIN);
                }}
                disabled={loading}
              >
                Back to Password Login
              </button>
            </div>
          </>
        ) : mode === MODES.FORGOT_PASSWORD ? (
          <ForgotPasswordForm
            identity={identity}
            setIdentity={setIdentity}
            onRequest={requestPasswordReset}
            onVerify={verifyPasswordReset}
            onComplete={completePasswordReset}
            onBack={() => {
              setForgotIdentity(null);
              setError("");
              setMode(MODES.LOGIN);
            }}
            loading={loading}
            error={error}
          />
        ) : (
          <>
            <div className="auth-heading">
              <h2>
                {mode === MODES.LOGIN
                  ? "Welcome back"
                  : "Create your account"}
              </h2>

              <p>
                {mode === MODES.LOGIN
                  ? "Sign in to continue ordering with FoodAI."
                  : "Create an account to keep your cart and orders tied to you."}
              </p>
            </div>

            <AuthForm
              mode={mode}
              identity={identity}
              setIdentity={setIdentity}
              onLogin={handleLogin}
              onSignup={handleSignup}
              onRequestLoginOtp={
                requestLoginOtp
              }
              onForgotPassword={() => {
                setError("");
                setMode(MODES.FORGOT_PASSWORD);
              }}
              loading={loading}
              error={error}
            />

            <div className="auth-switch">
              {mode === MODES.LOGIN ? (
                <>
                  <span>
                    Don't have an account?
                  </span>

                  <button
                    type="button"
                    onClick={() => {
                      setMode(
                        MODES.SIGNUP
                      );
                      setError("");
                    }}
                  >
                    Create account
                  </button>
                </>
              ) : (
                <>
                  <span>
                    Already have an account?
                  </span>

                  <button
                    type="button"
                    onClick={() => {
                      setMode(
                        MODES.LOGIN
                      );
                      setError("");
                    }}
                  >
                    Sign in
                  </button>
                </>
              )}
            </div>

            {error &&
              mode === MODES.LOGIN &&
              error.includes(
                "Verification successful"
              ) && (
                <div className="auth-success">
                  {error}
                </div>
              )}
          </>
        )}
        </div>
      </div>
    </div>
  );
}

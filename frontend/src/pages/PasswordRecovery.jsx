import { useEffect, useState } from "react";
import { api, errMsg } from "@/lib/api";
import { toast } from "sonner";
import { Link, useParams } from "react-router-dom";
import { AlertCircle, Eye, EyeOff, KeyRound, Mail, Phone, RotateCcw } from "lucide-react";

export function ForgotPassword() {
  const [step, setStep] = useState("email"); // email | otp | done
  const [email, setEmail] = useState("");
  const [mobile, setMobile] = useState("");
  const [otp, setOtp] = useState("");
  const [p1, setP1] = useState("");
  const [p2, setP2] = useState("");
  const [showP1, setShowP1] = useState(false);
  const [showP2, setShowP2] = useState(false);
  const [busy, setBusy] = useState(false);
  const [formErr, setFormErr] = useState("");
  const [cooldown, setCooldown] = useState(0);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  const sendOtp = async (e) => {
    if (e) e.preventDefault();
    setFormErr("");
    if (!email.trim()) {
      setFormErr("Enter your registered email address.");
      return;
    }
    if (mobile.replace(/\D/g, "").length < 6) {
      setFormErr("Enter your registered mobile number.");
      return;
    }
    setBusy(true);
    try {
      await api.post("/auth/request-otp", {
        email: email.trim(),
        mobile: mobile.trim(),
      });
      setStep("otp");
      setCooldown(30);
      toast.success("Verified! A 6-digit OTP has been sent to your email.");
    } catch (err) {
      const msg = errMsg(err);
      setFormErr(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const resetWithOtp = async (e) => {
    e.preventDefault();
    setFormErr("");
    const cleanOtp = otp.replace(/\D/g, "");
    if (cleanOtp.length !== 6) {
      setFormErr("Enter the 6-digit OTP sent to your email.");
      return;
    }
    if (p1.length < 8) {
      setFormErr("Password must be at least 8 characters.");
      return;
    }
    if (p1 !== p2) {
      setFormErr("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await api.post("/auth/reset-with-otp", {
        email: email.trim(),
        otp: cleanOtp,
        new_password: p1,
      });
      setStep("done");
      toast.success("Password updated. Please sign in.");
    } catch (err) {
      const msg = errMsg(err);
      setFormErr(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4 sm:p-6 bg-[#F8F9FA]">
      <div className="w-full max-w-md bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-md">
        <div className="mb-6">
          <img
            src="/logo.png"
            alt="TaskBoard"
            className="h-9 w-auto max-w-[200px] object-contain mb-1.5"
          />
          <div className="text-[11px] text-slate-500 font-medium">Password Recovery</div>
        </div>

        {formErr && (
          <div className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 font-medium flex items-start gap-2" data-testid="fp-error">
            <AlertCircle size={15} className="shrink-0 mt-0.5" />
            <span>{formErr}</span>
          </div>
        )}

        {step === "email" && (
          <form onSubmit={sendOtp} className="space-y-4">
            <div>
              <h2 className="text-xl sm:text-2xl font-bold text-slate-800 tracking-tight">Forgot password?</h2>
              <p className="text-xs sm:text-sm text-slate-500 mt-1">
                Verify your registered Email and Mobile Number to receive a 6-digit OTP.
              </p>
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1">
                Registered Email
              </label>
              <div className="relative">
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="fe-input pr-9"
                  data-testid="fp-email"
                  placeholder="name@focusengineering.in"
                />
                <Mail size={15} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400" />
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1">
                Registered Mobile Number
              </label>
              <div className="relative">
                <input
                  type="tel"
                  required
                  value={mobile}
                  onChange={(e) => setMobile(e.target.value)}
                  className="fe-input pr-9"
                  data-testid="fp-mobile"
                  placeholder="e.g. 9876543210"
                />
                <Phone size={15} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400" />
              </div>
            </div>
            <button type="submit" disabled={busy} className="fe-btn-primary w-full py-2.5 font-semibold shadow-xs" data-testid="fp-submit">
              {busy ? "Verifying & Sending OTP…" : "Verify & Send OTP"}
            </button>
          </form>
        )}

        {step === "otp" && (
          <form onSubmit={resetWithOtp} className="space-y-4">
            <div>
              <h2 className="text-xl sm:text-2xl font-bold text-slate-800 tracking-tight">Verify OTP &amp; Reset</h2>
              <p className="text-xs text-slate-500 mt-1">
                Enter the 6-digit OTP sent to <span className="font-semibold text-slate-700">{email}</span> (valid for 10 minutes).
              </p>
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1">6-Digit OTP</label>
              <div className="relative">
                <input
                  type="text"
                  inputMode="numeric"
                  maxLength={6}
                  required
                  value={otp}
                  onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                  className="fe-input tracking-[0.35em] font-bold text-center text-base pr-9"
                  data-testid="fp-otp"
                  placeholder="••••••"
                />
                <KeyRound size={15} className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400" />
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1">New Password (min 8 chars)</label>
              <div className="relative">
                <input
                  type={showP1 ? "text" : "password"}
                  required
                  minLength={8}
                  value={p1}
                  onChange={(e) => setP1(e.target.value)}
                  className="fe-input pr-10"
                  data-testid="fp-new-password"
                  placeholder="••••••••"
                />
                <button
                  type="button"
                  onClick={() => setShowP1(!showP1)}
                  className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600 cursor-pointer"
                  tabIndex={-1}
                >
                  {showP1 ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1">Confirm Password</label>
              <div className="relative">
                <input
                  type={showP2 ? "text" : "password"}
                  required
                  minLength={8}
                  value={p2}
                  onChange={(e) => setP2(e.target.value)}
                  className="fe-input pr-10"
                  data-testid="fp-confirm-password"
                  placeholder="••••••••"
                />
                <button
                  type="button"
                  onClick={() => setShowP2(!showP2)}
                  className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600 cursor-pointer"
                  tabIndex={-1}
                >
                  {showP2 ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>

            <button type="submit" disabled={busy} className="fe-btn-primary w-full py-2.5 font-semibold shadow-xs" data-testid="fp-reset-submit">
              {busy ? "Verifying & Resetting…" : "Verify OTP & Reset Password"}
            </button>

            <div className="flex items-center justify-between text-xs pt-1">
              <button
                type="button"
                onClick={() => { setStep("email"); setOtp(""); setFormErr(""); }}
                className="text-slate-500 hover:text-slate-800 cursor-pointer"
              >
                Change details
              </button>
              <button
                type="button"
                disabled={cooldown > 0 || busy}
                onClick={() => sendOtp()}
                className="inline-flex items-center gap-1 text-[#264494] font-semibold disabled:text-slate-400 hover:underline cursor-pointer"
                data-testid="fp-resend-otp"
              >
                <RotateCcw size={12} /> {cooldown > 0 ? `Resend in ${cooldown}s` : "Resend OTP"}
              </button>
            </div>
          </form>
        )}

        {step === "done" && (
          <div className="space-y-4">
            <h2 className="text-xl font-bold text-emerald-700 tracking-tight">Password updated!</h2>
            <p className="text-xs sm:text-sm text-slate-600">
              Your password has been reset successfully. You can now sign in with your new password.
            </p>
            <Link to="/login" className="fe-btn-primary w-full py-2.5 text-center font-semibold inline-block" data-testid="fp-login-link">
              Go to sign in →
            </Link>
          </div>
        )}

        <div className="text-xs text-center mt-5 pt-3 border-t border-slate-100">
          <Link to="/login" className="text-[#264494] font-medium hover:underline">
            ← Back to sign in
          </Link>
        </div>
      </div>
    </div>
  );
}

export function ResetPassword() {
  const { token } = useParams();
  const [p1, setP1] = useState("");
  const [p2, setP2] = useState("");
  const [showP1, setShowP1] = useState(false);
  const [showP2, setShowP2] = useState(false);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    if (p1.length < 8) return toast.error("Password must be at least 8 characters");
    if (p1 !== p2) return toast.error("Passwords do not match");
    setBusy(true);
    try {
      await api.post("/auth/reset-password", { token, new_password: p1 });
      setDone(true);
      toast.success("Password updated. Please sign in.");
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Invalid or expired link");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4 sm:p-6 bg-[#F8F9FA]">
      <form onSubmit={submit} className="w-full max-w-md bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-md">
        <div className="mb-6">
          <img
            src="/logo.png"
            alt="TaskBoard"
            className="h-9 w-auto max-w-[200px] object-contain mb-1.5"
          />
          <div className="text-[11px] text-slate-500 font-medium">New Password</div>
        </div>

        <h2 className="text-xl sm:text-2xl font-bold text-slate-800 tracking-tight">Reset password</h2>

        <div className="mt-6 space-y-4">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1">New Password (min 8 chars)</label>
            <div className="relative">
              <input
                type={showP1 ? "text" : "password"}
                required
                minLength={8}
                value={p1}
                onChange={(e) => setP1(e.target.value)}
                className="fe-input pr-10"
                placeholder="••••••••"
              />
              <button
                type="button"
                onClick={() => setShowP1(!showP1)}
                className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600 transition-colors cursor-pointer"
                aria-label={showP1 ? "Hide password" : "Show password"}
                tabIndex={-1}
              >
                {showP1 ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1">Confirm Password</label>
            <div className="relative">
              <input
                type={showP2 ? "text" : "password"}
                required
                minLength={8}
                value={p2}
                onChange={(e) => setP2(e.target.value)}
                className="fe-input pr-10"
                placeholder="••••••••"
              />
              <button
                type="button"
                onClick={() => setShowP2(!showP2)}
                className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600 transition-colors cursor-pointer"
                aria-label={showP2 ? "Hide password" : "Show password"}
                tabIndex={-1}
              >
                {showP2 ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          </div>
        </div>

        <button type="submit" disabled={busy} className="fe-btn-primary mt-6 w-full py-2.5 font-semibold shadow-xs">
          {busy ? "Resetting…" : "Reset password"}
        </button>

        {done && (
          <div className="text-xs text-center mt-4">
            <Link to="/login" className="text-[#264494] font-semibold hover:underline">
              Go to sign in →
            </Link>
          </div>
        )}
      </form>
    </div>
  );
}

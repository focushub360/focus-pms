import React, { useMemo, useState } from "react";
import { Check, ChevronsUpDown, User } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { cn } from "@/lib/utils";

export default function EmployeeSelector({
  employees = [],
  value,
  currentUserId,
  onChange,
  disabled = false,
}) {
  const [open, setOpen] = useState(false);

  const selected = useMemo(
    () => employees.find((e) => e.id === value) || null,
    [employees, value]
  );

  return (
    <div className="space-y-1" data-testid="checklist-employee-selector">
      <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
        Employee
      </label>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            disabled={disabled}
            role="combobox"
            aria-expanded={open}
            data-testid="checklist-employee-trigger"
            className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl border border-slate-200 bg-slate-50/70 hover:bg-white text-left text-xs text-slate-800 transition-colors cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed focus:outline-none focus:ring-2 focus:ring-[#1A73E8]/30 focus:border-[#1A73E8]"
          >
            <span className="flex items-center gap-2 min-w-0 flex-1">
              <User size={13} className="text-[#264494] shrink-0" />
              <span className="truncate font-semibold">
                {selected ? selected.name : "Select employee..."}
              </span>
              {selected?.id === currentUserId && (
                <span className="text-[9px] font-bold px-1.5 py-0.2 rounded-full bg-blue-50 text-[#1A73E8] border border-blue-200 shrink-0">
                  You
                </span>
              )}
            </span>
            <ChevronsUpDown size={13} className="text-slate-400 shrink-0" />
          </button>
        </PopoverTrigger>
        <PopoverContent
          className="w-[var(--radix-popover-trigger-width)] min-w-[240px] p-0 rounded-xl shadow-lg border border-slate-200"
          align="start"
        >
          <Command>
            <CommandInput
              placeholder="Search employee or dept..."
              className="h-9 text-xs"
              data-testid="checklist-employee-search"
            />
            <CommandList className="max-h-56 fe-scroll">
              <CommandEmpty className="py-4 text-xs text-slate-400">
                No matching employee found.
              </CommandEmpty>
              <CommandGroup>
                {employees.map((emp) => {
                  const isSelected = emp.id === value;
                  const isMe = emp.id === currentUserId;
                  const searchVal = `${emp.name} ${emp.department || ""} ${emp.team || ""} ${emp.designation || ""}`;
                  return (
                    <CommandItem
                      key={emp.id}
                      value={searchVal}
                      onSelect={() => {
                        onChange?.(emp.id);
                        setOpen(false);
                      }}
                      data-testid={`checklist-employee-option-${emp.id}`}
                      className="text-xs cursor-pointer py-2 px-2.5 flex items-center gap-2"
                    >
                      <Check
                        size={13}
                        className={cn(
                          "shrink-0 text-[#1A73E8]",
                          isSelected ? "opacity-100" : "opacity-0"
                        )}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="font-semibold text-slate-800 truncate flex items-center gap-1.5">
                          <span className="truncate">{emp.name}</span>
                          {isMe && (
                            <span className="text-[9px] font-bold px-1.5 rounded-full bg-blue-50 text-[#1A73E8] border border-blue-200 shrink-0">
                              You
                            </span>
                          )}
                        </div>
                        {(emp.department || emp.designation) && (
                          <div className="text-[10px] text-slate-400 truncate">
                            {[emp.department, emp.designation].filter(Boolean).join(" · ")}
                          </div>
                        )}
                      </div>
                    </CommandItem>
                  );
                })}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
      {selected?.department && (
        <div className="text-[10px] text-slate-400 px-0.5 truncate">
          {selected.department}
        </div>
      )}
    </div>
  );
}
